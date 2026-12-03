import io, tempfile, unittest, types, sys
from pathlib import Path
from unittest.mock import Mock, AsyncMock, patch
from PIL import Image
from nexus_appearance import (DEFAULT_FILE, image_extension, file_banner, materialize, url_banner, text_parts, MAX_BYTES)
from test_nex_ai_transport import m

class Assets(unittest.TestCase):
    def test_default_gif(self):
        mode,url,raw,name=materialize(None)
        self.assertEqual(mode,'default');self.assertEqual(name,'nexus-commands.gif')
        self.assertEqual(image_extension(raw),'gif')
        with Image.open(io.BytesIO(raw)) as im:self.assertGreater(im.n_frames,1)
    def test_upload_roundtrip(self):
        out=io.BytesIO();Image.new('RGB',(10,10)).save(out,format='PNG')
        value=file_banner(out.getvalue());self.assertEqual(materialize(value)[2],out.getvalue())
    def test_original_animation_preserved(self):
        raw=DEFAULT_FILE.read_bytes();self.assertEqual(materialize(file_banner(raw))[2],raw)
    def test_url(self):
        self.assertEqual(materialize(url_banner('https://example.com/banner.gif'))[1],'https://example.com/banner.gif')
    def test_bad_url(self):
        for u in ['http://example.com/a','javascript:alert(1)','https://user:pwd@example.com/a','https://example.com/a b','https://example.com:123/a']:
            with self.subTest(u=u),self.assertRaises(ValueError):url_banner(u)
    def test_invalid_file(self):
        for raw in [b'fake',b'',b'X'*(MAX_BYTES+1)]:
            with self.assertRaises(ValueError):file_banner(raw)
    def test_none(self):self.assertEqual(materialize({'mode':'none'}),('none',None,None,None))
    def test_text_fields_and_links(self):
        e=types.SimpleNamespace(title='Nex',description='Hola',fields=[types.SimpleNamespace(name='Fuentes',value='[Fuente](https://example.com)')])
        self.assertIn('[Fuente](https://example.com)',text_parts(e)[0])
    def test_text_long(self):
        e=types.SimpleNamespace(title='Nex',description='texto '*650,fields=[])
        parts=text_parts(e);self.assertGreater(len(parts),1);self.assertTrue(all(len(p)<=1850 for p in parts))

class Preferences(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot=Mock();self.bot.user.id=4321
        self.client=Mock();self.client.get_guild_data.return_value={'nex_ai_provider':'gemini','other':True}
        self.n=m.Nex(self.bot,123,self.client,Mock())
        self.ui=types.SimpleNamespace(set_command_banner=Mock(),text_banner=Mock(return_value=('',{})))
    async def test_owner_format(self):
        with self.assertRaises(PermissionError):await self.n.choose_format(99,'text')
        self.client.set_guild_data.assert_not_called()
    async def test_owner_banner(self):
        with self.assertRaises(PermissionError):await self.n.choose_banner(99,{'mode':'none'})
        self.client.set_guild_data.assert_not_called()
    async def test_save_format_preserve(self):
        await self.n.choose_format(123,'text');self.assertEqual(self.n.response_format,'text')
        self.client.set_guild_data.assert_called_once_with('config',4321,{'nex_ai_provider':'gemini','other':True,'nex_ai_format':'text'})
    async def test_format_failure_no_change(self):
        self.client.set_guild_data.side_effect=RuntimeError('offline')
        with self.assertRaises(RuntimeError):await self.n.choose_format(123,'text')
        self.assertEqual(self.n.response_format,'embed')
    async def test_save_banner_preserve(self):
        with patch.dict(sys.modules,{'nexus_ui':self.ui}):await self.n.choose_banner(123,{'mode':'none'})
        self.client.set_guild_data.assert_called_once_with('config',4321,{'nex_ai_provider':'gemini','other':True,'nexus_command_banner':{'mode':'none'}})
        self.ui.set_command_banner.assert_called_once_with(('none',None,None,None))
    async def test_reload(self):
        self.client.get_guild_data.return_value={'nex_ai_provider':'nexus','nex_ai_format':'text','nexus_command_banner':{'mode':'none'}}
        with patch.dict(sys.modules,{'nexus_ui':self.ui}):await self.n.load_appearance()
        self.assertEqual(self.n.response_format,'text');self.assertEqual(self.n.banner_mode,'none');self.assertEqual(await self.n.current(),'nexus')
    async def test_local_merge(self):
        self.n.client=None
        with tempfile.TemporaryDirectory() as td:
            self.n.path=Path(td)/'settings.json'
            await self.n.choose_format(123,'text');await self.n.choose(123,'off')
            with patch.dict(sys.modules,{'nexus_ui':self.ui}):await self.n.choose_banner(123,{'mode':'none'})
            self.assertEqual(self.n._read_settings(),{'nex_ai_format':'text','nex_ai_provider':'off','nexus_command_banner':{'mode':'none'}})
    async def test_text_mode_send(self):
        self.n.response_format='text';e=types.SimpleNamespace(title='Nex',description='Hola',fields=[]);send=AsyncMock();view=Mock()
        with patch.dict(sys.modules,{'nexus_ui':self.ui}):await self.n._send_answer(send,e,view)
        self.assertEqual(send.call_args.kwargs['content'],'**Nex**\n\nHola');self.assertIs(send.call_args.kwargs['view'],view);self.assertNotIn('embed',send.call_args.kwargs)
    async def test_embed_mode_send(self):
        e=Mock();e.image.url=None;send=AsyncMock()
        with patch.object(m,'banner',return_value={}):await self.n._send_answer(send,e)
        self.assertIs(send.call_args.kwargs['embed'],e)
    async def test_text_mode_attachment(self):
        self.n.response_format='text';e=types.SimpleNamespace(title='Nex',description='Hola',fields=[]);send=AsyncMock();attachment=Mock()
        self.ui.text_banner.return_value=('',{'file':attachment})
        with patch.dict(sys.modules,{'nexus_ui':self.ui}):await self.n._send_answer(send,e)
        self.assertIs(send.call_args.kwargs['file'],attachment);attachment.close.assert_called_once()
