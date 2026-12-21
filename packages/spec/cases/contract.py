"""Offline checks for the shared client cases. The client still has to execute each example."""

import re

# Each step starts with exactly one action. The other fields belong to that action.
STEPS = {
    "call": "as listener",
    "retry": "as",
    "expect": "response stream",
    "send": "",
    "end": "",
    "wait": "",
    "quiet": "",
    "settle": "done ok result error",
    "heard": "calls",
    "setKey": "",
    "close": "",
    "stop": "",
}


def fields(obj, required, optional=""):
    if not isinstance(obj, dict):
        raise ValueError("expected an object")
    missing = set(required.split()) - obj.keys()
    extra = obj.keys() - set(required.split()) - set(optional.split())
    if missing:
        raise ValueError(f"missing {sorted(missing)}")
    if extra:
        raise ValueError(f"unknown fields {sorted(extra)}")


def one_of(obj, *options):
    found = obj.keys() & options
    if len(found) != 1:
        raise ValueError(f"expected exactly one of {list(options)}")
    return found.pop()


def outcome(obj, *options):
    choice = one_of(obj, *options)
    if choice == "ok" and obj["ok"] is not True:
        raise ValueError("ok must be true")
    if choice == "error":
        kind = obj["error"].get("kind")
        if not isinstance(kind, str) or not kind:
            raise ValueError("expected an error kind")


def check_script(script):
    calls = set()
    listeners = {}
    checked = set()
    if not isinstance(script, list) or not script:
        raise ValueError("expected a nonempty script")
    for index, step in enumerate(script, 1):
        try:
            action = one_of(step, *STEPS)
            fields(step, action, STEPS[action])
            value = step[action]
            if action in {"end", "close", "quiet"} and value is not True:
                raise ValueError(f"{action} must be true")
            if action == "wait" and (type(value) is not int or value <= 0):
                raise ValueError("wait needs a positive number of milliseconds")
            if action in {"retry", "settle", "stop"} and value not in calls:
                raise ValueError(f"unknown call {value!r}")
            if action in {"call", "retry"}:
                name = step["as"]
                if not name or name in calls:
                    raise ValueError(f"invalid or repeated call name {name!r}")
                calls.add(name)
                if "listener" in step:
                    listener = step["listener"]
                    if not listener or listener in listeners:
                        raise ValueError(f"invalid or repeated listener {listener!r}")
                    listeners[listener] = name
            if action == "expect":
                if one_of(step, "response", "stream") == "stream" and step["stream"] is not True:
                    raise ValueError("stream must be true")
            if action == "settle":
                outcome(step, "result", "error", "ok")
                checked.add(value)
            if action == "heard":
                if value not in listeners or not isinstance(step["calls"], list):
                    raise ValueError(f"expected a known listener and list of calls for {value!r}")
                checked.add(listeners[value])
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            raise ValueError(f"step {index}: {exc}") from exc
    if not calls:
        raise ValueError("script must exercise a call")
    if missing := calls - checked:
        raise ValueError(f"add settle or heard for {sorted(missing)}")


def check_call(call, routes, resources, scripted):
    if "query" in call:
        fields(
            call,
            "query steps method" if scripted else "query steps run",
            "args" if scripted else "",
        )
        if call["query"] not in resources:
            raise ValueError(f"unknown query {call['query']!r}")
        if not scripted and (not isinstance(call["run"], list) or not call["run"]):
            raise ValueError("run must name a query runner")
    else:
        fields(call, "method" if scripted else "method args", "args")
    if not isinstance(call.get("args", []), list):
        raise ValueError("args must be a list")
    if call.get("method") == "raw.request":
        args = call["args"]
        # The older (method, path, options) form can target a newer server.
        if len(args) > 1 and isinstance(args[1], str):
            return args[0], args[1]
        route = args[0]
        if route not in routes:
            raise ValueError(f"unknown raw route {route!r} in OpenAPI")
        for status, answer in routes[route]["responses"].items():
            content = answer.get("content", {})
            if status.startswith("2") and (
                "text/event-stream" in content or "application/json" not in content
            ):
                raise ValueError(f"raw route {route!r} needs a JSON response without a stream")


def check_request(request, routes, patterns, reads):
    actual = f"{request['method']} {request['path']}"
    route = (
        actual
        if actual in routes
        else next((name for name, pattern in patterns.items() if pattern.fullmatch(actual)), None)
    )
    if not route:
        raise ValueError(f"unknown request {actual!r} in OpenAPI")
    parameters = routes[route]["parameters"]
    keyed = route not in reads and ("header", "Idempotency-Key") in parameters
    if bool(request.get("keyed")) != keyed:
        requirement = "keyed=True or an exact key" if keyed else "keyed=False or no key"
        raise ValueError(f"{route}: expected {requirement}")
    query = {name for location, name in parameters if location == "query"}
    if unknown := request.get("query", {}).keys() - query:
        raise ValueError(f"{route}: unknown query parameters {sorted(unknown)}")
    return route


def check_case(case, routes, patterns, reads, resources):
    if "client" in case:
        fields(case["client"], "", "keepAccess maxGetUrlLength")
    if "script" in case:
        fields(case, "name script", "client")
        steps = case["script"]
        check_script(steps)
        calls = [step["call"] for step in steps if "call" in step]
        exchanges = [step for step in steps if "expect" in step]
    else:
        fields(case, "name call exchanges", "client result error")
        outcome(case, "result", "error")
        calls = [case["call"]]
        exchanges = case["exchanges"]
        for exchange in exchanges:
            fields(exchange, "request response")
    legacy = set()
    for call in calls:
        if target := check_call(call, routes, resources, "script" in case):
            legacy.add(target)
    raw = any(call.get("method") == "raw.request" for call in calls)
    covered = set()
    for exchange in exchanges:
        if "response" in exchange:
            response = exchange["response"]
            fields(response, "status", "body text headers")
            one_of(response, "body", "text")
            if type(response["status"]) is not int or not 200 <= response["status"] <= 599:
                raise ValueError("expected an HTTP response status between 200 and 599")
        request = exchange.get("request", exchange.get("expect"))
        fields(request, "method path", "query body key keyed ifSession")
        key = request.get("keyed", False)
        if not isinstance(key, bool) and not (isinstance(key, str) and key):
            raise ValueError("keyed must be a boolean or an exact key")
        if (request["method"], request["path"]) in legacy:
            continue
        route = check_request(request, routes, patterns, () if raw else reads)
        if exchange.get("stream"):
            answer = routes[route]["responses"].get("200", {})
            if "text/event-stream" not in answer.get("content", {}):
                raise ValueError(f"{route}: stream requires an event-stream response")
        covered.add(route)
    # A raw request exercises the transport, not a client's named operation.
    return set() if raw else covered


def validate(suites, names, api):
    routes = {}
    for path, methods in api["paths"].items():
        if not path.startswith("/v1/"):
            continue
        for method, operation in methods.items():
            if "responses" not in operation:
                continue
            parameters = set()
            for p in operation.get("parameters", []):
                if "$ref" in p:
                    p = api["components"]["parameters"][p["$ref"].split("/")[-1]]
                parameters.add((p["in"], p["name"]))
            routes[f"{method.upper()} {path}"] = {
                "parameters": parameters,
                "responses": operation["responses"],
            }
    patterns = {
        route: re.compile(
            "".join(
                "[^/?#]+" if bit.startswith("{") else re.escape(bit)
                for bit in re.split(r"(\{[^}]+\})", route)
            )
        )
        for route in routes
        if "{" in route
    }
    resources = names["resources"]
    resource_names = set(resources.values())
    if len(resources) != len(resource_names) or set(names["types"]) != resource_names:
        raise ValueError("names.json: resources need unique names and matching types")
    if set(names["keys"]) - resource_names:
        raise ValueError("names.json: unknown resource in keys")
    required = set(names["operations"].values()) | {f"GET {path}" for path in resources}
    if missing := required - routes.keys():
        raise ValueError(f"names.json: missing from OpenAPI: {sorted(missing)}")

    # Query resources support field selection. Plain lists have no select parameter.
    queries = {
        name
        for path, name in resources.items()
        if ("query", "select") in routes[f"GET {path}"]["parameters"]
    }
    reads = {names["operations"].get(name, "") for name in names.get("readOnlyPosts", [])}
    if any(not route.startswith("POST ") for route in reads):
        raise ValueError("names.json: readOnlyPosts must name declared POST operations")

    covered = set()
    for suite, cases in suites.items():
        for case in cases:
            try:
                covered.update(check_case(case, routes, patterns, reads, queries))
            except (ValueError, KeyError, TypeError, IndexError, AttributeError) as exc:
                raise ValueError(f"{suite}.py / {case['name']}: {exc}") from exc
    missing = set(names["operations"].values()) - covered
    for path, name in resources.items():
        if name in queries and {f"GET {path}", f"POST {path}/query"}.isdisjoint(covered):
            missing.add(f"GET {path}")
    if missing:
        raise ValueError(
            f"add shared examples using the client (not raw.request) for {sorted(missing)}"
        )
