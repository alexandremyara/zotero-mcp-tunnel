import logging

logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)

import json, os, re
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.parse import urlencode
from urllib.error import HTTPError, URLError
from dotenv import load_dotenv
from mcp.server.fastmcp import FastMCP
load_dotenv(Path(__file__).with_name('.env'))
mcp=FastMCP('Zotero')
LOCAL='http://127.0.0.1:23119/api/users/0'
REMOTE='https://api.zotero.org/users/'+os.environ['ZOTERO_USER_ID']
def key(k):
    if not re.fullmatch(r'[A-Z0-9]{8}',k): raise ValueError('Invalid Zotero key')
    return k
def api(path, method='GET', data=None, remote=False, version=None, **params):
    h={'Zotero-API-Version':'3','Content-Type':'application/json'}
    if remote: h['Zotero-API-Key']=os.environ['ZOTERO_API_KEY']
    if version is not None: h['If-Unmodified-Since-Version']=str(version)
    req=Request((REMOTE if remote else LOCAL)+path+('?' + urlencode(params) if params else ''),data=None if data is None else json.dumps(data).encode(),headers=h,method=method)
    try:
        with urlopen(req,timeout=30) as r:
            raw=r.read(); result=json.loads(raw) if raw else {'status':r.status}
            if isinstance(result,dict) and result.get('failed'): raise RuntimeError(str(result['failed']))
            return result
    except HTTPError as e:
        hints={403:'Access denied; check API permissions',404:'Object not found',409:'Conflict or invalid collection',412:'Concurrent modification; reread before retrying',429:'Rate limited; retry later'}
        raise RuntimeError(f'HTTP {e.code}: {hints.get(e.code,e.reason)}') from None
    except (URLError, TimeoutError) as e:
        raise RuntimeError('Zotero connection failed or timed out') from None

def all_pages(path, remote=False):
    result=[]
    while True:
        page=api(path,remote=remote,limit=100,start=len(result))
        result.extend(page)
        if len(page)<100: return result

def exists(path, remote=False):
    return api(path,remote=remote)

def nonempty(value):
    if not value.strip(): raise ValueError('Empty value')
    return value
def change(k,fields):
    p='/items/'+key(k); old=api(p,remote=True)
    if all(old['data'].get(k,0 if k=='deleted' else None)==v for k,v in fields.items()): return {'status':200,'unchanged':True}
    return api(p,'PATCH',fields,True,old['version'])
def alter(k,field,fn):
    p='/items/'+key(k); old=api(p,remote=True)
    previous=old['data'].get(field,[]); new=fn(previous)
    if new==previous: return {'status':200,'unchanged':True}
    return api(p,'PATCH',{field:new},True,old['version'])
@mcp.tool()
def list_collections(remote:bool=False)->list:
    return all_pages('/collections',remote)
@mcp.tool()
def search_papers(query:str='',limit:int=20,start:int=0,remote:bool=False)->list:
    return api('/items/top',remote=remote,q=query,limit=max(1,min(100,limit)),start=max(0,start))
@mcp.tool()
def get_paper(item_key:str,remote:bool=False)->dict:
    return api('/items/'+key(item_key),remote=remote)
@mcp.tool()
def get_collection_items(collection_key:str,limit:int=100,start:int=0,remote:bool=False)->list:
    p='/collections/'+key(collection_key); exists(p,remote)
    return api(p+'/items/top',remote=remote,limit=max(1,min(100,limit)),start=max(0,start))
@mcp.tool()
def get_children(item_key:str,remote:bool=False)->list:
    p='/items/'+key(item_key); exists(p,remote)
    return all_pages(p+'/children',remote)
@mcp.tool()
def create_paper(title:str,item_type:str='journalArticle',creators:list[dict]|None=None,date:str='',doi:str='',url:str='',collections:list[str]|None=None)->dict:
    nonempty(title)
    for k in collections or []: exists('/collections/'+key(k),True)
    d={'itemType':item_type,'title':title,'creators':creators or [],'date':date,'url':url,'collections':[key(k) for k in collections or []]}
    if doi: d['DOI']=doi
    return api('/items','POST',[d],True)
@mcp.tool()
def create_collection(name:str,parent_key:str='')->dict:
    nonempty(name)
    if parent_key: exists('/collections/'+key(parent_key),True)
    return api('/collections','POST',[{'name':name,'parentCollection':key(parent_key) if parent_key else False}],True)
@mcp.tool()
def create_note(item_key:str,note:str)->dict:
    exists('/items/'+key(item_key),True)
    return api('/items','POST',[{'itemType':'note','parentItem':key(item_key),'note':note}],True)
@mcp.tool()
def update_paper(item_key:str,fields:dict)->dict:
    if set(fields)&{'key','version','itemType','deleted'}: raise ValueError('Protected fields')
    return change(item_key,fields)
@mcp.tool()
def rename_collection(collection_key:str,name:str)->dict:
    p='/collections/'+key(collection_key); old=api(p,remote=True); d=old['data']; nonempty(name)
    if d['name']==name: return {'status':200,'unchanged':True}
    d['name']=name
    return api(p,'PUT',d,True,old['version'])
@mcp.tool()
def add_to_collection(item_key:str,collection_key:str)->dict:
    exists('/collections/'+key(collection_key),True)
    return alter(item_key,'collections',lambda a:list(dict.fromkeys(a+[key(collection_key)])))
@mcp.tool()
def remove_from_collection(item_key:str,collection_key:str)->dict:
    return alter(item_key,'collections',lambda a:[x for x in a if x!=key(collection_key)])
@mcp.tool()
def add_tag(item_key:str,tag:str)->dict:
    nonempty(tag)
    return alter(item_key,'tags',lambda a:a if any(x['tag']==tag for x in a) else a+[{'tag':tag}])
@mcp.tool()
def remove_tag(item_key:str,tag:str)->dict:
    return alter(item_key,'tags',lambda a:[x for x in a if x['tag']!=tag])
@mcp.tool()
def trash_paper(item_key:str,confirm:bool=False)->dict:
    if not confirm: raise ValueError('Confirmation required')
    return change(item_key,{'deleted':1})
@mcp.tool()
def restore_paper(item_key:str)->dict:
    return change(item_key,{'deleted':0})
def delete(path,confirm):
    if not confirm: raise ValueError('Confirmation required')
    if os.environ.get('ZOTERO_ALLOW_PERMANENT_DELETE')!='1': raise ValueError('Permanent deletion disabled locally')
    old=api(path,remote=True); return api(path,'DELETE',remote=True,version=old['version'])
@mcp.tool()
def delete_paper(item_key:str,confirm:bool=False)->dict:
    return delete('/items/'+key(item_key),confirm)
@mcp.tool()
def delete_collection(collection_key:str,confirm:bool=False)->dict:
    return delete('/collections/'+key(collection_key),confirm)
@mcp.tool()
def health_check()->dict:
    result={}
    for remote in (False,True):
        try:
            api('/collections',remote=remote,limit=1); status={'ok':True}
        except Exception as e: status={'ok':False,'error':str(e)}
        result['remote' if remote else 'local']=status
    return result
@mcp.tool()
def get_library_stats(remote:bool=False)->dict:
    return {'collections':len(all_pages('/collections',remote)), 'top_level_items':len(all_pages('/items/top',remote)), 'source':'remote' if remote else 'local'}
@mcp.tool()
def get_server_info()->dict:
    return {'version':'4.0.0','tools':26,'permanent_delete_enabled':os.environ.get('ZOTERO_ALLOW_PERMANENT_DELETE')=='1'}

import pdf_manager


@mcp.tool()
def find_pdf(item_key: str) -> dict:
    """Find open-access PDF candidates for a Zotero item."""
    return pdf_manager.find_pdf(item_key)


@mcp.tool()
def attach_pdf(item_key: str, pdf_url: str = "") -> dict:
    """Find, verify and attach a PDF to a Zotero item.
    Existing PDF attachments are preserved.
    """
    return pdf_manager.attach_pdf(item_key, pdf_url)


@mcp.tool()
def get_attachments(item_key: str, remote: bool = False) -> list:
    """List attachments belonging to a Zotero item."""
    return pdf_manager.get_attachments(item_key, remote)


@mcp.tool()
def get_pdf_info(attachment_key: str) -> dict:
    """Return PDF metadata, page count, size and checksum."""
    return pdf_manager.get_pdf_info(attachment_key)


@mcp.tool()
def read_pdf(
    attachment_key: str,
    start_page: int = 1,
    end_page: int = 5,
    max_chars: int = 30000
) -> dict:
    """Extract PDF text using one-based page numbers.
    Maximum 20 pages and 30000 characters per request.
    """
    return pdf_manager.read_pdf(
        attachment_key,
        start_page,
        end_page,
        max_chars
    )


if __name__=='__main__': mcp.run(transport='stdio')
