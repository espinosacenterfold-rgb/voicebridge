"""Per-user AI configuration. The API key is kept in the local config file on this computer."""
import json,os,tempfile
from pathlib import Path
from diagnostics import data_directory
from text_gateway import custom_profile_data,load_profile


class ServiceSettings:
    def __init__(self,directory=None):
        self.path=(Path(directory) if directory else data_directory())/'ai-service.json'

    def current_path(self,default):
        if self.path.is_file():
            try:load_profile(self.path);return self.path
            except (ValueError,KeyError,TypeError,OSError):pass
        return Path(default)

    def save(self,name,base_url,model,token_field='max_tokens',options=None,allow_usage=False,api_key=''):
        data=custom_profile_data(name,base_url,model,token_field,options,allow_usage=allow_usage,api_key=api_key)
        self.path.parent.mkdir(parents=True,exist_ok=True)
        handle,temporary=tempfile.mkstemp(prefix='.ai-service-',suffix='.json',dir=self.path.parent)
        try:
            with os.fdopen(handle,'w',encoding='utf-8') as output:json.dump(data,output,ensure_ascii=False,indent=2)
            load_profile(temporary)
            os.replace(temporary,self.path)
        finally:
            if os.path.exists(temporary):os.unlink(temporary)
        return load_profile(self.path)
