"""Verified TLS reuse; inherited proxy routes keep the existing urllib transport."""
import io,ssl,urllib.error,urllib.parse,urllib.request
import urllib3

class PoolReply:
    def __init__(self,response):
        self.response=response;self.status=response.status;self.headers=response.headers;self.complete=False
    def __enter__(self):return self
    def read(self,size):
        value=self.response.read(size);self.complete=len(value)<size;return value
    def __exit__(self,*args):
        if self.complete:self.response.release_conn()
        else:self.response.close()

class PooledOpener:
    def __init__(self):self.pool=urllib3.PoolManager(ssl_context=ssl.create_default_context())
    def __call__(self,request,timeout=8):
        hostname=urllib.parse.urlsplit(request.full_url).hostname;proxies=urllib.request.getproxies()
        if (proxies.get('http') or proxies.get('https')) and not urllib.request.proxy_bypass(hostname):
            from text_gateway import NoRedirect
            return urllib.request.build_opener(NoRedirect()).open(request,timeout=timeout)
        try:
            response=self.pool.request(request.get_method(),request.full_url,body=request.data,headers=dict(request.header_items()),
                timeout=urllib3.Timeout(connect=timeout,read=timeout),redirect=False,retries=False,preload_content=False)
        except urllib3.exceptions.HTTPError as exc:raise OSError('HTTPS connection failed') from exc
        if response.status>=300:
            data=response.read(16384);headers=response.headers;status=response.status;response.close()
            raise urllib.error.HTTPError(request.full_url,status,'API HTTP error',headers,io.BytesIO(data))
        return PoolReply(response)
