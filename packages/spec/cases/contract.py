"""Offline checks for the shared client cases. The client still has to execute each example."""

import re
from contextlib import contextmanager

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


@contextmanager
def at(location):
    try:
        yield
    except (ValueError, KeyError, TypeError, IndexError, AttributeError) as exc:
        raise ValueError(f"{location}: {exc}") from exc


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
    if not isinstance(obj, dict):
        raise ValueError("expected an object")
    found = obj.keys() & options
    if len(found) != 1:
        raise ValueError(f"expected exactly one of {list(options)}")
    return found.pop()


def outcome(obj, *options):
    choice = one_of(obj, *options)
    if choice == "ok" and obj["ok"] is not True:
        raise ValueError("ok must be true")
    if choice == "error":
        error = obj["error"]
        kind = error.get("kind") if isinstance(error, dict) else None
        if not isinstance(kind, str) or not kind:
            raise ValueError('expected an error kind in an object like {"kind": "argument"}')


def check_script(script):
    calls = set()
    listeners = {}
    checked = set()
    if not isinstance(script, list) or not script:
        raise ValueError("expected a nonempty script")
    for index, step in enumerate(script, 1):
        with at(f"step {index}"):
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
                name = step.get("as")
                if not name:
                    raise ValueError(f'{action} needs a unique call name in "as"')
                if name in calls:
                    raise ValueError(f"repeated call name {name!r}. Use a unique name in 'as'.")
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
                if value not in listeners or not isinstance(step.get("calls"), list):
                    raise ValueError(f"expected a known listener and list of calls for {value!r}")
                checked.add(listeners[value])
    if not calls:
        raise ValueError("script must exercise a call")
    if missing := calls - checked:
        raise ValueError(f"add settle or heard for {sorted(missing)}")


def is_method_name(value):
    return isinstance(value, str) and bool(value.strip())


def check_invocation(value, location):
    if not isinstance(value, list) or not value or not is_method_name(value[0]):
        raise ValueError(f"{location} must be [method, ...args] with a method name")


def check_query_steps(steps, location):
    if not isinstance(steps, list):
        raise ValueError(f"{location} must be a list")
    for index, step in enumerate(steps):
        check_invocation(step, f"{location}[{index}]")
        check_argument(step[1:], f"{location}[{index}].args")


def check_argument(value, location):
    if isinstance(value, list):
        for index, item in enumerate(value):
            check_argument(item, f"{location}[{index}]")
    elif isinstance(value, dict):
        # The runner interprets these markers only in single-key objects.
        if value.keys() == {"$steps"}:
            check_query_steps(value["$steps"], f"{location}.$steps")
        elif value.keys() == {"$bytes"}:
            if not isinstance(value["$bytes"], str):
                raise ValueError(f"{location}.$bytes must be a base64 string")
        else:
            for name, item in value.items():
                check_argument(item, f"{location}.{name}")


def check_call(call, routes, resources, scripted):
    if not isinstance(call, dict):
        raise ValueError("expected a call object with a method or query")
    if "query" in call:
        fields(
            call,
            "query steps method" if scripted else "query steps run",
            "args" if scripted else "",
        )
        if call["query"] not in resources:
            available = ", ".join(sorted(resources)) or "none"
            raise ValueError(f"unknown query {call['query']!r}. Available queries: {available}")
        check_query_steps(call["steps"], "steps")
        if not scripted:
            check_invocation(call["run"], "run")
    else:
        fields(call, "method" if scripted else "method args", "args")
    if "method" in call and not is_method_name(call["method"]):
        raise ValueError("method must be a nonempty string")
    args = call.get("args", [])
    if not isinstance(args, list):
        raise ValueError("args must be a list")
    check_argument(args, "args")
    if call.get("method") == "raw.request":
        # The older (method, path, options) form can target a newer server.
        if len(args) > 1 and isinstance(args[1], str):
            return args[0], args[1]
        if not args or not isinstance(args[0], str):
            raise ValueError('raw.request needs a route in args[0], for example "GET /v1/health"')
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
    supplied = request.get("query", {})
    if not isinstance(supplied, dict):
        raise ValueError(f"{route}: query must be an object of parameter names and values")
    if unknown := supplied.keys() - query:
        allowed = ", ".join(sorted(query)) or "none"
        raise ValueError(
            f"{route}: unknown query parameters {sorted(unknown)}. Allowed parameters: {allowed}"
        )
    return route


def check_case(case, routes, patterns, reads, resources):
    if "client" in case:
        fields(case["client"], "", "keepAccess maxGetUrlLength")
    scripted = "script" in case
    if scripted:
        fields(case, "name script", "client")
        steps = case["script"]
        check_script(steps)
        calls = [(f"step {i}", step["call"]) for i, step in enumerate(steps, 1) if "call" in step]
        exchanges = [(f"step {i}", step) for i, step in enumerate(steps, 1) if "expect" in step]
    else:
        fields(case, "name call exchanges", "client result error")
        outcome(case, "result", "error")
        calls = [("call", case["call"])]
        exchanges = [(f"exchange {i}", pair) for i, pair in enumerate(case["exchanges"], 1)]
    legacy = set()
    raw = False
    for location, call in calls:
        with at(location):
            if target := check_call(call, routes, resources, scripted):
                legacy.add(target)
            if call.get("method") == "raw.request":
                raw = True
    covered = set()
    for location, exchange in exchanges:
        with at(location):
            if not scripted:
                fields(exchange, "request response")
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
            with at(f"packages/spec/cases/source/{suite}.py / {case['name']}"):
                covered.update(check_case(case, routes, patterns, reads, queries))
    missing = set(names["operations"].values()) - covered
    for path, name in resources.items():
        if name in queries and {f"GET {path}", f"POST {path}/query"}.isdisjoint(covered):
            missing.add(f"GET {path}")
    if missing:
        raise ValueError(
            f"add shared examples using the client (not raw.request) for {sorted(missing)}"
        )
