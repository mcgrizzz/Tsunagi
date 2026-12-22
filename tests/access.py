def key_required(key, role="default", name="Test app"):
    return {"apps": [{"name": name, "key": key, "role": role}], "no_key_local_role": "none"}
