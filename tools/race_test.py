import json
import threading
import urllib.request

URL = "http://127.0.0.1:8000/claim"
results = []

def hit():
    data = json.dumps({"attendee_id": "A2", "benefit": "entry"}).encode()
    req = urllib.request.Request(URL, data=data, headers={"Content-Type": "application/json"})
    results.append(json.load(urllib.request.urlopen(req))["result"])

threads = [threading.Thread(target=hit) for _ in range(20)]
for t in threads: t.start()
for t in threads: t.join()

print("green:", results.count("green"), " red:", results.count("red"))