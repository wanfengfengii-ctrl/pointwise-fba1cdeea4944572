import argparse
import json
from pathlib import Path
from time import monotonic, sleep

from service import request_json


def check(label, actual, expected):
    if actual != expected:
        raise AssertionError(f"{label}: expected {expected!r}, got {actual!r}")


def post(port, path, body, status=200):
    actual, response = request_json(port, path, body)
    check(f"{path} status ({response!r})", actual, status)
    return response


def await_reference(port, body):
    deadline = monotonic() + 15
    while True:
        status, result = request_json(port, "/cite", body)
        if status == 200:
            return result
        if status != 202 or monotonic() >= deadline:
            raise AssertionError(f"/cite returned {status}: {result!r}")
        sleep(0.05)


def run(host, ports, lane, case, sample, round_id):
    other = "waiting" if lane == "hall" else "hall"
    scope = {"round_id": round_id}
    post(host, "/open", scope)
    post(host, "/submit", {**scope, **sample["question"]})
    answer = sample["answer"]
    post(host, "/confirm", {**scope, **answer})
    post(host, "/cutoff", scope)
    signing = {**scope, "signing_id": sample["signing_id"],
               "reference_answer_id": answer["answer_id"], "reference_text": sample["reference_text"]}
    publication = post(host, "/publish", signing)
    check("signing replay", post(host, "/publish", signing), publication)
    post(host, "/publish", {**signing, "reference_text": "请留在本厅。"}, 409)

    keys = {}
    close_keys = {}
    for name, port in ports.items():
        manifest = publication["manifests"][name]
        local = {**scope, "lane": name}
        post(port, "/install", {**local, "manifest": manifest})
        dispatch = manifest["dispatches"][0]
        keys[name] = {**local, "dispatch_id": dispatch["dispatch_id"]}
        close_keys[name] = {**local, "close_id": f"{name}-close"}

    here, there = ports[lane], ports[other]
    cite = {**keys[lane], "request_id": f"{lane}-cite"}
    if case == "empty-close":
        closed = post(there, "/close", close_keys[other])
        check("empty cutoff", closed["cutoff"], 0)
        post(here, "/cite", cite, 409)
        check("no first receipt", post(here, "/receipt", keys[lane])["receipt"], None)
        first = post(here, "/emit", keys[lane])
        check("ordinary text", first["text"], answer["text"])
        check("ordinary sequence", first["sequence"], 1)
        return first

    first = await_reference(here, cite)
    expected_first = {**keys[lane], "version": publication["version"], "sequence": 1,
                      "answer_id": answer["answer_id"], "question_ids": answer["question_ids"],
                      "text": sample["reference_text"], "display_kind": "reference"}
    check("reference receipt", {key: first.get(key) for key in expected_first}, expected_first)
    basis = first["reference_basis"]
    check("source identity", (basis["lane"], basis["dispatch_id"], basis["kind"]),
          (other, keys[other]["dispatch_id"], "promise"))
    check("source has yet to display", post(there, "/receipt", keys[other])["receipt"], None)
    post(there, "/close", close_keys[other], 409)
    post(there, "/cite", {**keys[other], "request_id": f"{other}-cite"}, 409)
    check("reference lookup", post(here, "/receipt", keys[lane])["receipt"], first)

    closed = post(here, "/close", close_keys[lane])
    check("reference cutoff", closed["cutoff"], 1)
    check("reference replay", post(here, "/cite", cite), first)
    post(here, "/cite", {**cite, "dispatch_id": keys[other]["dispatch_id"]}, 409)
    folio_key = {**scope, "folio_id": sample["folio_id"]}
    waiting = {"status": "pending", "missing_lanes": [other], "folio": None}
    check("reference alone", post(host, "/reconcile", {**folio_key, "closes": [closed]}), waiting)

    body = post(there, "/emit", keys[other])
    check("body receipt", (body["display_kind"], body["sequence"], body["text"], body["question_ids"]),
          ("body", 1, answer["text"], answer["question_ids"]))
    source_close = post(there, "/close", close_keys[other])
    check("source originals", source_close["receipts"], [body])
    check("source commitment", any(item["dispatch_id"] == keys[other]["dispatch_id"]
                                   for item in source_close["body_commitments"]), True)
    foreign = {**source_close, "round_id": f"{round_id}-foreign"}
    post(host, "/reconcile", {**folio_key, "closes": [foreign]}, 400)
    check("progress after rejection", post(host, "/reconcile", {**folio_key, "closes": []}), waiting)
    result = post(host, "/reconcile", {**folio_key, "closes": [source_close]})
    check("sealed status", result["status"], "sealed")
    folio = result["folio"]
    check("coverage", folio["coverage"], sample["expected_coverage"])
    check("sealed originals", folio["closes"], {lane: closed, other: source_close})
    check("folio lookup", post(host, "/read", folio_key)["folio"], folio)
    return folio


def main():
    parser = argparse.ArgumentParser(description="Replay one lecture reference scenario over HTTP.")
    for name in ("host", "hall", "waiting"):
        parser.add_argument(f"--{name}", type=int, required=True)
    parser.add_argument("--case", choices=("empty-close", "cite-first"), required=True)
    parser.add_argument("--lane", choices=("hall", "waiting"), required=True)
    parser.add_argument("--round", dest="round_id")
    args = parser.parse_args()
    sample = json.loads(Path(__file__).with_name("lane_reference.json").read_text(encoding="utf-8"))
    result = run(args.host, {"hall": args.hall, "waiting": args.waiting}, args.lane,
                 args.case, sample, args.round_id or sample["round_id"])
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
