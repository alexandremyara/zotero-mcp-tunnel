import asyncio, json, sys
from pathlib import Path
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
async def main():
    p=StdioServerParameters(command=sys.executable,args=[str(Path(__file__).with_name('server.py'))])
    async with stdio_client(p) as (r,w):
        async with ClientSession(r,w) as s:
            await s.initialize()
            names={t.name for t in (await s.list_tools()).tools}
            assert len(names)==26 and {'find_pdf','attach_pdf','get_attachments','get_pdf_info','read_pdf'}<=names
            for name in ['get_server_info','health_check']:
                result=await s.call_tool(name,{})
                assert not result.isError
                d=json.loads(result.content[0].text)
                if name=='get_server_info': assert d['version']=='4.0.0' and d['tools']==26
                else:
                    assert d['remote']['ok'], 'Remote Zotero API unavailable'
                    if not d['local']['ok']: print('WARNING: local Zotero API unavailable; enable it in Zotero')
            print('MCP smoke test OK')
if __name__=='__main__': asyncio.run(main())
