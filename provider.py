"""Cloud model gateway: Groq primary, OpenRouter free-only fallback."""
import json, os, time, urllib.error, urllib.request

GROQ_URL='https://api.groq.com/openai/v1/chat/completions'
OPENROUTER_URL='https://openrouter.ai/api/v1/chat/completions'
PRIMARY_MODEL='openai/gpt-oss-120b'
FALLBACK_MODEL='openrouter/free'

class ProviderError(RuntimeError): pass

def _clean(messages):
    # Send only standard fields so extra provider fields cannot cause 400 errors.
    out=[]
    for m in messages:
        role=m.get('role')
        if role=='assistant':
            c={'role':'assistant','content':m.get('content') or ''}
            if m.get('tool_calls'):
                c['tool_calls']=[{'id':tc.get('id'),'type':'function','function':{'name':tc['function']['name'],'arguments':tc['function'].get('arguments') or '{}'}} for tc in m['tool_calls']]
            out.append(c)
        elif role=='tool':
            out.append({'role':'tool','tool_call_id':m.get('tool_call_id'),'content':m.get('content','')})
        else:
            out.append({'role':role,'content':m.get('content','')})
    return out

class Gateway:
    def __init__(self, transport=None):
        self.transport=transport or self._http
        self.events=[]
        self.active='groq'
        self.max_calls=int(os.getenv('MAX_MODEL_CALLS','16'))
        self.calls=0
    @staticmethod
    def _http(url, key, body):
        request=urllib.request.Request(url,data=json.dumps(body).encode('utf-8'),method='POST',headers={
            'Authorization':'Bearer '+key,'Content-Type':'application/json','User-Agent':'AssetWorksNewsletterPrototype/1.0'})
        with urllib.request.urlopen(request,timeout=120) as response:
            return json.load(response)
    def _request(self, provider, messages, tools):
        if provider=='groq':
            key=os.getenv('GROQ_API_KEY');url=GROQ_URL;model=os.getenv('GROQ_MODEL',PRIMARY_MODEL)
        else:
            key=os.getenv('OPENROUTER_API_KEY');url=OPENROUTER_URL;model=FALLBACK_MODEL
        if not key: raise ProviderError(provider+' API key missing')
        # Fallback is deliberately pinned to OpenRouter's free-only router.
        body={'model':model,'messages':_clean(messages),'stream':False,'temperature':0.2}
        if tools:
            body['tools']=tools
            body['tool_choice']='auto'
        try:
            result=self.transport(url,key,body)
        except urllib.error.HTTPError as ex:
            detail=ex.read(500).decode('utf-8','replace')
            raise ProviderError('HTTP '+str(ex.code)+': '+detail[:400]) from None
        if not isinstance(result,dict) or not result.get('choices'):raise ProviderError('Malformed response from '+provider)
        msg=result['choices'][0].get('message')
        if not isinstance(msg,dict):raise ProviderError('Missing assistant message from '+provider)
        self.events.append({'provider':provider,'model_requested':model,'model_returned':result.get('model',model),'status':'success','usage':result.get('usage',{})})
        return msg
    def chat(self,messages,tools):
        if self.calls>=self.max_calls:raise ProviderError('Model call budget exceeded')
        self.calls+=1
        order=['openrouter'] if self.active=='openrouter' else ['groq','openrouter']
        errors=[]
        for provider in order:
            try:
                msg=self._request(provider,messages,tools)
                self.active=provider
                return msg
            except (ProviderError,urllib.error.HTTPError,urllib.error.URLError,TimeoutError,OSError,ValueError,KeyError) as exc:
                status=getattr(exc,'code',None)
                self.events.append({'provider':provider,'status':'failed','http_status':status,'error':str(exc)[:300]})
                errors.append(provider+': '+str(exc))
                if provider=='groq':
                    self.active='openrouter'
                    continue
        raise ProviderError('Both configured routes unavailable: '+' | '.join(errors))
