from app import node_extra
_orig = node_extra.apply_edits
def _spy(db_, event, items, from_peer=None, stats=None):
    print("SPY event", event.id, event.super_event_id, "from_peer", from_peer, "n_items", len(items or []))
    u = node_extra._Users(db_, event.tenant_id, event, {}).within(event)
    for r in items or []:
        print("  get", r.get("cedula"), u.get(str(r.get("cedula"))), node_extra._when(r.get("at")), r.get("field"))
    n = _orig(db_, event, items, from_peer, stats)
    print("SPY n", n, stats)
    return n
node_extra.apply_edits = _spy


def test_noop():
    pass
