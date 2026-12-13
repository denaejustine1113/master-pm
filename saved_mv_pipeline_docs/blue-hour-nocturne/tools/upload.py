import json, sys, urllib.request
def upload(path, ctype):
    req=urllib.request.Request("https://rest.alpha.fal.ai/storage/upload/initiate?storage_type=fal-cdn-v3",
        data=json.dumps({"content_type":ctype,"file_name":path.split("/")[-1]}).encode(),
        headers={"Content-Type":"application/json","Authorization":"Key proxy-injected"})
    r=json.load(urllib.request.urlopen(req,timeout=60))
    put=urllib.request.Request(r["upload_url"],data=open(path,"rb").read(),method="PUT",headers={"Content-Type":ctype})
    urllib.request.urlopen(put,timeout=120).read()
    return r["file_url"]
if __name__=="__main__":
    print(upload(sys.argv[1],sys.argv[2]))
