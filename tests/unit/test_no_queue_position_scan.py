import app.services.queue_monitor as qm
import app.routes.status as status_mod


def test_scan_functions_deleted():
    assert not hasattr(qm, "get_queue_position")
    assert not hasattr(qm, "get_pending_task_ids")


def test_status_route_does_not_import_position():
    assert not hasattr(status_mod, "get_queue_position")
