import unittest
from unittest.mock import patch
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from nexus_campaigns import active_campaign, select_channel, price_lines, ReceiptStore, positive_id, configured_guild_ids

NOW = datetime(2026, 11, 30, tzinfo=timezone.utc)
DATA = dict(title='Oferta especial Navidad', enabled=True, proDiscount=5, premiumDiscount=10, endsAt=NOW+timedelta(days=15))

class Channel:
    def __init__(self, id, name, public=True, send=True, embed=True, position=0):
        self.id, self.name, self.position = id, name, position
        self.public, self.send, self.embed = public, send, embed
    def permissions_for(self, who):
        return SimpleNamespace(view_channel=self.public if who=='everyone' else True, send_messages=self.send, embed_links=self.embed)

def guild(*channels):
    return SimpleNamespace(me='bot', default_role='everyone', text_channels=list(channels), system_channel=None,
                           get_channel=lambda id: next((c for c in channels if c.id==id),None))

class Ref:
    def __init__(self, db, key): self.db, self.key = db, key
    def get(self, **kwargs): return SimpleNamespace(to_dict=lambda:self.db.data.get(self.key))
class DB:
    def __init__(self): self.data={}
    def collection(self, name): return SimpleNamespace(document=lambda key:Ref(self,(name,key)))
    def transaction(self): return self
    def set(self, ref, data, merge=False): self.data[ref.key]={**self.data.get(ref.key,{}),**data}

class CampaignTests(unittest.TestCase):
    def test_active(self): self.assertIsNotNone(active_campaign(DATA,NOW))
    def test_disabled(self): self.assertIsNone(active_campaign({**DATA,'enabled':False},NOW))
    def test_expired(self): self.assertIsNone(active_campaign({**DATA,'endsAt':NOW},NOW))
    def test_no_discount(self): self.assertIsNone(active_campaign({**DATA,'proDiscount':0,'premiumDiscount':0},NOW))
    def test_invalid(self):
        for patch in [{'proDiscount':True},{'premiumDiscount':91},{'proDiscount':1.5},{'endsAt':'2027-01-01'},{'title':''}]:
            self.assertIsNone(active_campaign({**DATA,**patch},NOW))
    def test_price(self):
        rows=price_lines(active_campaign(DATA,NOW));self.assertIn('4,75 US$',rows[0][1]);self.assertIn('9,00 US$',rows[1][1])
    def test_only_discounted(self): self.assertEqual(len(price_lines(active_campaign({**DATA,'proDiscount':0},NOW))),1)
    def test_key_dedup(self):
        c=active_campaign(DATA,NOW);self.assertEqual(c.key,active_campaign(dict(DATA),NOW).key);self.assertNotEqual(c.key,active_campaign({**DATA,'proDiscount':20},NOW).key)
    def test_timezone_equivalence(self):
        self.assertEqual(active_campaign(DATA,NOW).key,active_campaign({**DATA,'endsAt':DATA['endsAt'].astimezone(timezone(timedelta(hours=-5)))},NOW).key)
    def test_channel_priority(self):
        a,b=Channel(1,'💬・general'),Channel(2,'📢・anúncios',position=10);self.assertIs(select_channel(guild(a,b)),b)
    def test_fallback(self):
        a,b,c=Channel(1,'anuncios',send=False),Channel(2,'general'),Channel(3,'staff-anuncios');self.assertIs(select_channel(guild(a,b,c)),b)
    def test_private_and_logs(self): self.assertIsNone(select_channel(guild(Channel(1,'anuncios',public=False),Channel(2,'logs'),Channel(3,'tickets'))))
    def test_explicit(self):
        a,b=Channel(1,'general'),Channel(2,'ofertas',public=False);self.assertIs(select_channel(guild(a,b),2),b);self.assertIsNone(select_channel(guild(a,b),9))
    def test_embed_permission(self): self.assertIsNone(select_channel(guild(Channel(1,'general',embed=False))))
    def test_id(self): self.assertEqual(positive_id('123'),123);self.assertEqual(positive_id('abc'),0)
    def test_multiple_guilds(self):
        with patch.dict('os.environ', {'NEXUSMUSIC_PROMO_GUILD_IDS':'123, 456,123','NEXUSMUSIC_PROMO_GUILD_ID':'999'}, clear=True):
            self.assertEqual(configured_guild_ids(777), (123,456))
    def test_legacy_guild(self):
        with patch.dict('os.environ', {'NEXUSMUSIC_PROMO_GUILD_ID':'999'}, clear=True):
            self.assertEqual(configured_guild_ids(777), (999,))
        with patch.dict('os.environ', {}, clear=True):
            self.assertEqual(configured_guild_ids(777), (777,))
    def test_invalid_guild_list(self):
        for raw in ('123,abc','123,','0,456'):
            with patch.dict('os.environ', {'NEXUSMUSIC_PROMO_GUILD_IDS':raw}, clear=True):
                with self.assertRaises(ValueError): configured_guild_ids(777)
    def test_persistent_receipt(self):
        db=DB();s=ReceiptStore(db,lambda f:f);state,token=s.claim(7,'k',NOW);self.assertEqual(state,'claimed');self.assertEqual(s.claim(7,'k',NOW)[0],'busy');self.assertTrue(s.finish(7,'k',token,NOW,SimpleNamespace(id=11,channel=SimpleNamespace(id=12))));self.assertEqual(ReceiptStore(db,lambda f:f).claim(7,'k',NOW+timedelta(days=1))[0],'sent');self.assertEqual(s.claim(8,'k',NOW)[0],'claimed')
    def test_retry_lease(self):
        s=ReceiptStore(DB(),lambda f:f);_,t=s.claim(7,'k',NOW);self.assertTrue(s.finish(7,'k',t,NOW));self.assertEqual(s.claim(7,'k',NOW+timedelta(seconds=30))[0],'busy');_,new=s.claim(7,'k',NOW+timedelta(seconds=61));self.assertNotEqual(new,t);self.assertFalse(s.finish(7,'k',t,NOW))

if __name__=='__main__': unittest.main()
