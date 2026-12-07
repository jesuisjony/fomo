import json, os, sys, urllib.request, urllib.error

HERE = os.path.dirname(os.path.abspath(__file__))
LOCAL_CONFIG = os.environ.get("FOMO_CONFIG", os.path.join(HERE, "config.local.json"))


def _local():
    if not os.path.exists(LOCAL_CONFIG):
        return {}
    with open(LOCAL_CONFIG) as f:
        data = json.load(f)
    if not isinstance(data, dict):
        sys.exit(f"{os.path.basename(LOCAL_CONFIG)} must hold a JSON object")
    return data


def setting(name, required=True):
    value = os.environ.get(name)
    if value is None:
        value = _local().get(name)
    if value is not None and not isinstance(value, str):
        value = json.dumps(value)
    if value is None or not value.strip():
        if required:
            sys.exit(f"missing setting {name}: set it in the environment or in {os.path.basename(LOCAL_CONFIG)}")
        return None
    return value.strip()


def req(method, url, body=None, headers=None, timeout=30):
    h = {"Content-Type": "application/json", "User-Agent": "fomo-admin/1.0"}
    h.update(headers or {})
    data = json.dumps(body).encode() if body is not None else None
    r = urllib.request.Request(url, data=data, headers=h, method=method)
    try:
        with urllib.request.urlopen(r, timeout=timeout) as resp:
            return resp.status, resp.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()


def admin(method, path, body=None):
    base = setting("WORKER_BASE_URL").rstrip("/")
    return req(method, base + path, body, {"Authorization": "Bearer " + setting("ADMIN_TOKEN")})
