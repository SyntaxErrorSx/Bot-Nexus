from urllib.parse import urlsplit,parse_qs
import unittest
from nexus_music_ai_core import triggered,intent,links,contains_secret,clean_answer

class TestNex(unittest.TestCase):
    def test_trigger(self):
        self.assertEqual(triggered('Nex, hola',123),'hola')
        self.assertEqual(triggered('<@!123> busca canción',123),'busca canción')
        self.assertEqual(triggered('hola <@123>',123),'hola')
        self.assertIsNone(triggered('nexus guard',123))
        self.assertIsNone(triggered('hola <@124>',123))
        self.assertIsNone(triggered('nexos',123))
    def test_music(self):
        for query in ['busca esta música Despacito','búscame la canción Despacito','busca Despacito','busca Despacito en Spotify','pásame la canción Despacito en YouTube']:
            with self.subTest(query=query):self.assertEqual(intent(query),('music','Despacito'))
    def test_research(self):
        self.assertEqual(intent('investiga la fotosíntesis'),('research','la fotosíntesis'))
        self.assertEqual(intent('busca información sobre Marte'),('research','Marte'))
    def test_normal(self):self.assertEqual(intent('cuánto es 5 + 7'),('chat','cuánto es 5 + 7'))
    def test_apk(self):
        self.assertEqual(intent('pásame el link de descarga de la APK')[0],'apk')
        self.assertEqual(intent('última versión')[0],'apk')
    def test_web(self):
        self.assertEqual(intent('link de la web')[0],'web')
        self.assertEqual(intent('página oficial de NexusMusic')[0],'web')
    def test_direct(self):
        l=links('foo','abc123_-ABC','A'*22)
        self.assertEqual(parse_qs(urlsplit(l['nexus']).query)['v'],['abc123_-ABC'])
        self.assertEqual(l['spotify'],'https://open.spotify.com/track/'+'A'*22)
    def test_search(self):
        l=links('A & B #','https://evil.test','bad')
        self.assertEqual(parse_qs(urlsplit(l['nexus']).query)['q'],['A & B #'])
        self.assertIn('/search/',l['spotify'])
        self.assertIn('/results?',l['youtube'])
    def test_secret(self):
        self.assertTrue(contains_secret('token: '+ 'a'*20))
        self.assertTrue(contains_secret('sk-proj-'+'a'*40))
        self.assertFalse(contains_secret('qué es una api'))
    def test_model_links(self):self.assertNotIn('evil.test',clean_answer('[fuente](https://evil.test) https://evil.test'))
