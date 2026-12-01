"""NexusMusic: announce active Firestore campaigns in configured Discord guilds."""
import asyncio
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import json
import logging
import os
import unicodedata
import uuid

log = logging.getLogger(__name__)
PROJECT = 'nexus-notifications-87d42'
RECEIPTS = 'nexusMusicDiscordCampaignReceipts'
STORE_URL = 'https://nexusmusicx.vercel.app/tienda'
POLL_SECONDS = 30


@dataclass(frozen=True)
class Campaign:
    title: str
    pro: int
    premium: int
    end: datetime

    @property
    def key(self):
        body = [self.title, self.pro, self.premium, self.end.isoformat()]
        return hashlib.sha256(json.dumps(body, ensure_ascii=False).encode()).hexdigest()


def active_campaign(data, now):
    if not isinstance(data, dict) or data.get('enabled') is not True:
        return None
    title, end = data.get('title'), data.get('endsAt')
    pro, premium = data.get('proDiscount'), data.get('premiumDiscount')
    if not isinstance(title, str) or not 0 < len(title.strip()) <= 100:
        return None
    if not isinstance(end, datetime) or end.tzinfo is None or end <= now:
        return None
    if any(type(p) is not int or not 0 <= p <= 90 for p in (pro, premium)) or not (pro or premium):
        return None
    return Campaign(title.strip(), pro, premium, end.astimezone(timezone.utc))


def normalized(name):
    return ''.join(c for c in unicodedata.normalize('NFKD', name.lower()) if c.isascii() and c.isalnum())


def select_channel(guild, explicit_id=0):
    """Never automatically select private, staff, bot-log or ticket channels."""
    def writable(ch):
        if ch is None or ch not in guild.text_channels or not guild.me:
            return False
        p = ch.permissions_for(guild.me)
        return p.view_channel and p.send_messages and p.embed_links

    if explicit_id:
        ch = guild.get_channel(explicit_id)
        return ch if writable(ch) else None
    candidates = []
    for ch in guild.text_channels:
        if not writable(ch) or not ch.permissions_for(guild.default_role).view_channel:
            continue
        name = normalized(ch.name)
        if any(x in name for x in ('staff','admin','modera','moderator','ticket','log','audit','privad','private','registro','botcommands','comandos','soporte','support','rules','reglas','verify','verifica')):
            continue
        if any(x in name for x in ('anuncio','announcement','avisos','novedad','noticia','news')):
            rank = 0
        elif any(x in name for x in ('general','chat','lobby','principal')):
            rank = 1
        elif ch == guild.system_channel:
            rank = 2
        else:
            rank = 3
        candidates.append((rank, ch.position, ch.id, ch))
    return min(candidates)[-1] if candidates else None


def usd(cents):
    return f'{cents // 100},{cents % 100:02d} US$'


def price_lines(c):
    return [(name, f'~~{usd(base*100)}~~ → **{usd(base*(100-pct))}** / 30 días\nAhorras **{pct}%**')
            for name, base, pct in [('Pro', 5, c.pro), ('Premium', 10, c.premium)] if pct]


class ReceiptStore:
    """Server-only Firestore lease; persistent deduplication across restarts."""
    def __init__(self, db, transactional):
        self.db, self.transactional = db, transactional

    def ref(self, guild_id, key):
        return self.db.collection(RECEIPTS).document(f'{guild_id}_{key}')

    def read_campaign(self):
        return self.db.collection('settings').document('nexusMusicCampaign').get(timeout=15).to_dict()

    def claim(self, guild_id, key, now):
        ref = self.ref(guild_id, key)
        token = uuid.uuid4().hex
        @self.transactional
        def txn(tx):
            d = ref.get(transaction=tx, timeout=15).to_dict() or {}
            if d.get('status') == 'sent':
                return 'sent', None
            lease = d.get('leaseUntil')
            if isinstance(lease, datetime) and lease > now:
                return 'busy', None
            tx.set(ref, {'status':'sending', 'token':token, 'leaseUntil':now+timedelta(minutes=3)}, merge=True)
            return 'claimed', token
        return txn(self.db.transaction())

    def finish(self, guild_id, key, token, now, message=None):
        ref = self.ref(guild_id, key)
        @self.transactional
        def txn(tx):
            d = ref.get(transaction=tx, timeout=15).to_dict() or {}
            if d.get('token') != token or d.get('status') != 'sending':
                return False
            if message is not None:
                tx.set(ref, {'status':'sent', 'sentAt':now, 'channelId':str(message.channel.id), 'messageId':str(message.id)}, merge=True)
            else:
                tx.set(ref, {'status':'retry', 'leaseUntil':now+timedelta(seconds=60)}, merge=True)
            return True
        return txn(self.db.transaction())


def positive_id(value):
    value = str(value or '').strip()
    return int(value) if value.isdecimal() and len(value) <= 22 and int(value) > 0 else 0


def configured_guild_ids(default_guild_id):
    raw = os.getenv('NEXUSMUSIC_PROMO_GUILD_IDS', '').strip()
    if raw:
        ids = [positive_id(part) for part in raw.split(',')]
        if not all(ids):
            raise ValueError('NEXUSMUSIC_PROMO_GUILD_IDS contiene un ID inválido')
        return tuple(dict.fromkeys(ids))
    guild_id = positive_id(os.getenv('NEXUSMUSIC_PROMO_GUILD_ID') or default_guild_id)
    return (guild_id,) if guild_id else ()


def setup_campaigns(bot, db, firestore, default_guild_id):
    """Register an independent on_ready listener without altering other monitors."""
    import discord
    try:
        guild_ids = configured_guild_ids(default_guild_id)
    except ValueError as exc:
        log.warning('%s; monitor de promociones desactivado.', exc)
        return
    channel_raw = os.getenv('NEXUSMUSIC_PROMO_CHANNEL_ID', '').strip()
    channel_id = positive_id(channel_raw)
    if not db or db.project != PROJECT or not guild_ids or (channel_raw and not channel_id):
        log.warning('Promociones NexusMusic desactivadas: comprobar Firebase, proyecto, GUILD_ID y canal opcional.')
        return
    store = ReceiptStore(db, firestore.transactional)
    delivered = set()
    pending = {}  # sent but receipt not yet committed; never send again in this process

    async def tick_guild(guild_id, c):
        now = datetime.now(timezone.utc)
        for (gid, key), (token, msg) in list(pending.items()):
            if gid != guild_id:
                continue
            confirmed = await asyncio.to_thread(store.finish, gid, key, token, now, msg)
            if not confirmed:
                log.warning('Promoción NexusMusic: confirmación de recibo no disponible; no se repite en esta sesión.')
            delivered.add((gid, key))
            pending.pop((gid, key), None)
        if not c or (guild_id, c.key) in delivered:
            return
        guild = bot.get_guild(guild_id)
        if guild is None:
            log.warning('Promociones NexusMusic: servidor %s no disponible.', guild_id)
            return
        # Discord channel IDs are global: use the explicit channel only in its own guild.
        explicit = channel_id if len(guild_ids) == 1 or guild.get_channel(channel_id) is not None else 0
        ch = select_channel(guild, explicit)
        if ch is None:
            log.warning('Promociones NexusMusic: servidor %s sin canal adecuado.', guild_id)
            return
        state, token = await asyncio.to_thread(store.claim, guild_id, c.key, now)
        if state == 'sent':
            delivered.add((guild_id, c.key))
            return
        if state != 'claimed':
            return
        try:
            # Do not send an offer that was disabled/changed while obtaining the lease.
            latest = active_campaign(await asyncio.to_thread(store.read_campaign), datetime.now(timezone.utc))
            if not latest or latest.key != c.key:
                await asyncio.to_thread(store.finish, guild_id, c.key, token, datetime.now(timezone.utc))
                return
            embed = discord.Embed(title='✦ ' + discord.utils.escape_markdown(c.title),
                                  description='Personaliza NexusMusic para Android con una oferta especial. Escuchar música sigue siendo gratuito.',
                                  color=0x36DA92, url=STORE_URL)
            for name, value in price_lines(c):
                embed.add_field(name=name, value=value, inline=False)
            end = int(c.end.timestamp())
            embed.add_field(name='Finaliza', value=f'<t:{end}:F> · <t:{end}:R>', inline=False)
            embed.set_footer(text='NexusMusic · Nexus Studios · Pago manual, sin renovación automática')
            view = discord.ui.View(timeout=None)
            view.add_item(discord.ui.Button(label='Ver oferta en la tienda', url=STORE_URL))
            msg = await asyncio.wait_for(ch.send(embed=embed, view=view, allowed_mentions=discord.AllowedMentions.none()), timeout=45)
        except Exception:
            await asyncio.to_thread(store.finish, guild_id, c.key, token, datetime.now(timezone.utc))
            raise
        pending[(guild_id, c.key)] = (token, msg)
        confirmed = await asyncio.to_thread(store.finish, guild_id, c.key, token, datetime.now(timezone.utc), msg)
        if not confirmed:
            log.warning('Promoción NexusMusic: recibo no confirmado; no se repite en esta sesión.')
        delivered.add((guild_id, c.key))
        pending.pop((guild_id, c.key), None)
        print(f'✅ Promoción NexusMusic enviada: guild={guild_id} canal={ch.id} mensaje={msg.id}', flush=True)

    async def tick():
        c = active_campaign(await asyncio.to_thread(store.read_campaign), datetime.now(timezone.utc))
        async def isolated(guild_id):
            try:
                await tick_guild(guild_id, c)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                log.warning('Promoción NexusMusic pendiente en servidor %s (%s); se reintentará.', guild_id, type(exc).__name__)
        await asyncio.gather(*(isolated(gid) for gid in guild_ids))

    async def monitor():
        print(f'✅ Monitor promociones NexusMusic activo (cada {POLL_SECONDS} segundos; servidores={guild_ids}).', flush=True)
        while not bot.is_closed():
            try:
                await bot.wait_until_ready()
                await tick()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                log.warning('Promoción NexusMusic pendiente (%s); se reintentará.', type(exc).__name__)
            await asyncio.sleep(POLL_SECONDS)

    @bot.listen('on_ready')
    async def start_nexus_campaign_monitor():
        task = getattr(bot, 'nexus_campaign_task', None)
        if task is None or task.done():
            bot.nexus_campaign_task = asyncio.create_task(monitor(), name='nexusmusic-campaigns')
