import os,unittest,urllib.error
from unittest.mock import patch
from provider import Gateway,PRIMARY_MODEL,FALLBACK_MODEL,ProviderError
class Tests(unittest.TestCase):
 def test_primary_success(self):
  def transport(url,key,body):return {'model':body['model'],'choices':[{'message':{'role':'assistant','content':'ok'}}]}
  with patch.dict(os.environ,{'GROQ_API_KEY':'fake','OPENROUTER_API_KEY':'fake'}):
   g=Gateway(transport);self.assertEqual(g.chat([],[])['content'],'ok');self.assertEqual(g.active,'groq');self.assertEqual(len(g.events),1)
 def test_failover_sticks_and_free_only(self):
  calls=[]
  def transport(url,key,body):
   calls.append(body['model'])
   if 'groq.com' in url:raise urllib.error.HTTPError(url,429,'rate limit',{},None)
   return {'model':'free-provider-model','choices':[{'message':{'role':'assistant','content':'ok'}}]}
  with patch.dict(os.environ,{'GROQ_API_KEY':'fake','OPENROUTER_API_KEY':'fake'}):
   g=Gateway(transport);g.chat([],[]);g.chat([],[])
  self.assertEqual(calls,[PRIMARY_MODEL,FALLBACK_MODEL,FALLBACK_MODEL]);self.assertEqual(g.active,'openrouter');self.assertEqual(g.events[-1]['model_returned'],'free-provider-model')
 def test_no_paid_fallback_and_fail_closed(self):
  def transport(url,key,body):raise urllib.error.HTTPError(url,503,'unavailable',{},None)
  with patch.dict(os.environ,{'GROQ_API_KEY':'fake','OPENROUTER_API_KEY':'fake'}):
   with self.assertRaises(ProviderError):Gateway(transport).chat([],[])
if __name__=='__main__':unittest.main()
