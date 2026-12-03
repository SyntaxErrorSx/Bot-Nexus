"""Global, owner-controlled branding. Never download arbitrary image URLs server-side."""
import base64
import binascii
import io
import re
from pathlib import Path
from urllib.parse import urlsplit
from PIL import Image

MAX_BYTES = 2 * 1024 * 1024
DEFAULT_FILE = Path(__file__).resolve().parent / 'assets' / 'commands.gif'
FORMATS = {'GIF':'gif','PNG':'png','JPEG':'jpg','WEBP':'webp'}


def image_extension(raw):
    if not isinstance(raw,bytes) or not 0 < len(raw) <= MAX_BYTES:
        raise ValueError('Imagen de máximo 2 MB.')
    try:
        with Image.open(io.BytesIO(raw)) as im:
            extension=FORMATS.get(im.format)
            if not extension or im.width*im.height > 4_000_000 or im.width>4096 or im.height>4096:
                raise ValueError()
            frames=getattr(im,'n_frames',1)
            if frames>180 or im.width*im.height*frames>100_000_000:
                raise ValueError()
            im.verify()
        with Image.open(io.BytesIO(raw)) as im:
            for idx in range(getattr(im,'n_frames',1)):
                im.seek(idx); im.load()
        return extension
    except Exception:
        raise ValueError('Imagen inválida, demasiado grande o animación demasiado extensa (GIF, PNG, JPG o WebP).') from None


def url_banner(url):
    url=str(url).strip()
    if len(url)>1500 or re.search(r'[\s<>\x00-\x1f\x7f]',url):raise ValueError('URL HTTPS inválida.')
    try:
        p=urlsplit(url)
        if p.scheme!='https' or not p.hostname or p.username or p.password or p.port not in (None,443):raise ValueError()
    except ValueError:raise ValueError('Usa una URL HTTPS directa a una imagen.') from None
    return {'mode':'url','url':url}


def file_banner(raw):
    return {'mode':'file','extension':image_extension(raw),'data':base64.b64encode(raw).decode('ascii')}


def materialize(value):
    """Return (mode, url, bytes, filename). Decode only when settings change."""
    if isinstance(value,dict):
        mode=value.get('mode')
        if mode=='none':return ('none',None,None,None)
        if mode=='url':return ('url',url_banner(value.get('url',''))['url'],None,None)
        if mode=='file':
            encoded=value.get('data','')
            if not isinstance(encoded,str) or len(encoded)>((MAX_BYTES+2)//3)*4:raise ValueError('Banner inválido.')
            try:raw=base64.b64decode(encoded,validate=True)
            except (ValueError,binascii.Error):raise ValueError('Banner inválido.') from None
            ext=image_extension(raw)
            return ('file',None,raw,'nexus-commands.'+ext)
    return ('default',None,DEFAULT_FILE.read_bytes(), 'nexus-commands.gif')


def text_parts(embed,limit=1850):
    """Keep fields and links in text mode, splitting long answers at line/word boundaries."""
    chunks=[]
    title=getattr(embed,'title',None)
    if title:chunks.append('**'+title+'**')
    if embed.description:chunks.append(embed.description)
    for field in embed.fields:chunks.append('**'+field.name+'**\n'+field.value)
    text='\n\n'.join(chunks) or 'Nex · NexusMusic'
    result=[]
    while len(text)>limit:
        pos=text.rfind('\n',0,limit+1)
        if pos<limit//2:pos=text.rfind(' ',0,limit+1)
        if pos<=0:pos=limit
        result.append(text[:pos]);text=text[pos:].lstrip()
    if text:result.append(text)
    return result
