"""Download a NuGet package and check it against NuGet's published SHA512. Usage: fetch_nuget.py <id> <out.nupkg>"""
import sys, json, gzip, hashlib, base64, urllib.request
pid, out = sys.argv[1].lower(), sys.argv[2]
def get(u):
    b = urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "generic-client"}), timeout=120).read()
    return gzip.decompress(b) if b[:2] == b"\x1f\x8b" else b
v = [x for x in json.loads(get(f"https://api.nuget.org/v3-flatcontainer/{pid}/index.json"))["versions"] if "-" not in x][-1]
leaf = json.loads(get(f"https://api.nuget.org/v3/registration5-gz-semver2/{pid}/{v}.json"))
ce = leaf["catalogEntry"]
cat = json.loads(get(ce if isinstance(ce, str) else ce["@id"]))
data = get(f"https://api.nuget.org/v3-flatcontainer/{pid}/{v}/{pid}.{v}.nupkg")
h = base64.b64encode(hashlib.sha512(data).digest()).decode()
assert cat["packageHashAlgorithm"] == "SHA512" and h == cat["packageHash"], "HASH MISMATCH"
open(out, "wb").write(data)
print(f"| {pid} {v} | api.nuget.org | sha512 (base64) {h} | match |")
