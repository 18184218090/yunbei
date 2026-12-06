import json, sys
d = json.load(open("cookie.json"))
parts = []
for 域, 表 in d.items():
    if isinstance(表, dict):
        for _, it in 表.items():
            if isinstance(it, dict) and it.get("Name"):
                parts.append("%s=%s" % (it["Name"], it["Value"]))
print("; ".join(parts))
