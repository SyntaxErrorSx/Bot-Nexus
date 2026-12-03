"""Transport and persistence tests with mocked Discord and HTTP (no live credentials)."""
import importlib.util, sys, types, unittest, tempfile
from pathlib import Path
from unittest.mock import patch, AsyncMock, Mock

# Load the module in isolation so this suite can also run without Discord.py.
discord=types.ModuleType('discord')
discord.AllowedMentions=types.SimpleNamespace(none=lambda:None)
discord.app_commands=types.SimpleNamespace()
updates=types.ModuleType('nexus_updates'); updates.Feed=Mock
ui=types.ModuleType('nexus_ui'); ui.banner=Mock
spec=importlib.util.spec_from_file_location('_nex_test_module',Path(__file__).resolve().parents[1]/'nexus_music_ai.py')
m=importlib.util.module_from_spec(spec)
with patch.dict(sys.modules,{'discord':discord,'nexus_updates':updates,'nexus_ui':ui}):spec.loader.exec_module(m)

class Tests(unittest.IsolatedAsyncioTestCase):
    async def test_gemini(self):
        with patch.dict('os.environ',{'GEMINI_API_KEY':'test-value','GEMINI_MODEL':'gemini-test'}),patch.object(m,'request_json',AsyncMock(return_value={'candidates':[{'content':{'parts':[{'text':'respuesta'}]}}]})) as call:
            self.assertEqual(await m.complete('gemini','hola'),'respuesta')
            self.assertEqual(call.call_args.kwargs['headers']['x-goog-api-key'],'test-value')
            self.assertIn('/models/gemini-test:generateContent',call.call_args.args[1])
    async def test_openrouter(self):
        with patch.dict('os.environ',{'OPENROUTER_API_KEY':'test-value','OPENROUTER_MODEL':'example/model'}),patch.object(m,'request_json',AsyncMock(return_value={'choices':[{'message':{'content':'hola'}}]})) as call:
            self.assertEqual(await m.complete('openrouter','hola'),'hola')
            self.assertEqual(call.call_args.args[1],'https://openrouter.ai/api/v1/chat/completions')
    async def test_nexus(self):
        with patch.dict('os.environ',{'NEXUS_API_KEY':'test-value','NEXUS_AI_MODEL':'Nexus-Nova'}),patch.object(m,'request_json',AsyncMock(return_value={'choices':[{'message':{'content':'hola'}}]})) as call:
            self.assertEqual(await m.complete('nexus','hola'),'hola')
            self.assertEqual(call.call_args.args[1],'https://www.nexusforms.lat/v1/chat/completions')
            self.assertEqual(call.call_args.kwargs['json']['model'],'Nexus-Nova')
    async def test_owner_only(self):
        n=m.Nex(Mock(),123,None,Mock())
        with self.assertRaises(PermissionError):await n.choose(321,'off')
    async def test_persistent(self):
        bot=Mock();bot.user.id=987;client=Mock();client.get_guild_data.return_value={'other_setting':True}
        n=m.Nex(bot,123,client,Mock())
        with patch.dict('os.environ',{'NEXUS_API_KEY':'test-value','NEXUS_AI_MODEL':'Nexus-Nova'}):await n.choose(123,'nexus')
        client.set_guild_data.assert_called_once_with('config',987,{'other_setting':True,'nex_ai_provider':'nexus'})
        client.get_guild_data.return_value={'nex_ai_provider':'nexus'}
        self.assertEqual(await m.Nex(bot,123,client,Mock()).current(),'nexus')
    async def test_local(self):
        with tempfile.TemporaryDirectory() as td:
            n=m.Nex(Mock(),123,None,Mock());n.path=Path(td)/'settings.json';await n.choose(123,'off')
            self.assertEqual(n._load(),'off')
    async def test_youtube(self):
        with patch.dict('os.environ',{'YOUTUBE_API_KEY':'test-value'}),patch.object(m,'request_json',AsyncMock(return_value={'items':[{'id':{'videoId':'abc123_-ABC'},'snippet':{'title':'Canción','channelTitle':'Artista'}}]})):
            self.assertEqual((await m.youtube('Canción'))['id'],'abc123_-ABC')
    async def test_spotify(self):
        with patch.dict('os.environ',{'SPOTIFY_CLIENT_ID':'id','SPOTIFY_CLIENT_SECRET':'secret'}),patch.object(m,'request_json',AsyncMock(side_effect=[{'access_token':'test'},{'tracks':{'items':[{'id':'A'*22,'name':'Canción','artists':[{'name':'Artista'}]}]}}])):
            self.assertEqual((await m.spotify('Canción'))['id'],'A'*22)
    async def test_research(self):
        with patch.dict('os.environ',{'BRAVE_SEARCH_API_KEY':''}),patch.object(m,'request_json',AsyncMock(return_value={'query':{'pages':[{'pageid':12,'title':'Marte','extract':'Planeta'}]}})):
            data,label=await m.research('Marte');self.assertEqual(data[0][1],'https://es.wikipedia.org/?curid=12')
