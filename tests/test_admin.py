from skunk_pc import admin
from skunk_pc.cups import CommandResult
from skunk_pc.admin import _native_job_failures, _native_job_origins
from skunk_pc.schemas import UsbPrinter


def test_add_response_includes_selected_media_type(monkeypatch) -> None:
    monkeypatch.setattr(admin, "_configure", lambda *args: None)

    message = admin.dispatch(
        "add",
        ["Gabriela", "usb://Zebra/TLP2844", "zebra", "epl2", "thermal"],
    )

    assert message == (
        "Impresora Gabriela configurada en 4×6, 203 DPI, "
        "EPL2, Thermal y URI estable"
    )


def test_add_response_for_generic_printer_uses_driverless_message(monkeypatch) -> None:
    monkeypatch.setattr(admin, "_configure", lambda *args: None)

    message = admin.dispatch(
        "add",
        ["Oficina_1", "ipp://192.168.1.50/ipp/print", "generic", "", ""],
    )

    assert message == (
        "Impresora Oficina_1 configurada con controlador automático "
        "(IPP Everywhere) y URI estable"
    )


def test_configure_zebra_printer_forces_label_settings(monkeypatch) -> None:
    commands: list[list[str]] = []

    def fake_run_command(arguments, **_kwargs):
        commands.append(arguments)
        return CommandResult(0, "", "")

    monkeypatch.setattr(admin, "run_command", fake_run_command)
    monkeypatch.setattr(
        admin,
        "discover_usb_printers",
        lambda **_kwargs: [
            UsbPrinter(
                uri="usb://Zebra/TLP2844",
                manufacturer="Zebra",
                model="TLP2844",
                serial="123",
                is_zebra=True,
            )
        ],
    )

    admin._configure("Gabriela", "usb://Zebra/TLP2844", "zebra", "epl2", "thermal")

    assert commands[0] == [
        "lpadmin", "-p", "Gabriela", "-v", "usb://Zebra/TLP2844",
        "-E", "-m", "drv:///sample.drv/zebraep2.ppd", "-D", "Gabriela",
        "-L", "Skunk PC",
        "-o", "printer-is-shared=true",
        "-o", "printer-error-policy=retry-job",
        "-o", "PageSize=w288h432",
        "-o", "media=w288h432",
        "-o", "Resolution=203dpi",
        "-o", "MediaType=Thermal",
        "-o", "usb-unidirectional-default=true",
    ]


def test_configure_generic_printer_uses_driverless_driver(monkeypatch) -> None:
    commands: list[list[str]] = []

    def fake_run_command(arguments, **_kwargs):
        commands.append(arguments)
        return CommandResult(0, "", "")

    monkeypatch.setattr(admin, "run_command", fake_run_command)

    admin._configure("Oficina_1", "ipp://192.168.1.50/ipp/print", "generic", "", "")

    assert commands[0] == [
        "lpadmin", "-p", "Oficina_1", "-v", "ipp://192.168.1.50/ipp/print",
        "-E", "-m", "everywhere", "-D", "Oficina_1", "-L", "Skunk PC",
        "-o", "printer-is-shared=true",
    ]
    assert commands[1] == ["cupsaccept", "Oficina_1"]
    assert commands[2] == ["cupsenable", "Oficina_1"]


def test_configure_generic_usb_rejects_device_not_detected(monkeypatch) -> None:
    monkeypatch.setattr(admin, "discover_usb_printers", lambda **_kwargs: [])

    try:
        admin._configure("Oficina_1", "usb://Canon/MX490", "generic", "", "")
    except Exception as exc:
        assert "no corresponde a un dispositivo USB conectado" in str(exc)
    else:
        raise AssertionError("Debía rechazar un USB no detectado")


def test_reboot_is_scheduled_without_accepting_arguments(monkeypatch) -> None:
    commands: list[tuple[list[str], int | None]] = []

    def fake_run_command(arguments, timeout=None, **_kwargs):
        commands.append((arguments, timeout))
        return CommandResult(0, "", "")

    monkeypatch.setattr(admin, "run_command", fake_run_command)

    message = admin.dispatch("reboot", [])

    assert commands == [
        (
            [
                "systemd-run",
                "--unit=skunk-pc-reboot",
                "--on-active=2s",
                "--collect",
                "systemctl",
                "reboot",
            ],
            10,
        )
    ]
    assert message == "Reinicio del servidor programado"


def test_purge_cancels_all_jobs_without_deleting_printer(monkeypatch) -> None:
    commands: list[list[str]] = []

    def fake_run_command(arguments, **_kwargs):
        commands.append(arguments)
        return CommandResult(0, "", "")

    monkeypatch.setattr(admin, "run_command", fake_run_command)

    message = admin.dispatch("purge", ["Gabriela"])

    assert commands == [
        ["lpstat", "-p", "Gabriela"],
        ["cancel", "-a", "-x", "Gabriela"],
    ]
    assert message == "Trabajos y registros fallidos de Gabriela eliminados"


def test_delete_cancels_jobs_removes_queue_and_verifies_result(monkeypatch) -> None:
    commands: list[list[str]] = []

    def fake_run_command(arguments, **_kwargs):
        commands.append(arguments)
        if arguments == ["lpstat", "-p", "Gabriela"] and len(commands) == 4:
            return CommandResult(1, "", "no existe")
        return CommandResult(0, "", "")

    monkeypatch.setattr(admin, "run_command", fake_run_command)

    message = admin.dispatch("delete", ["Gabriela"])

    assert commands == [
        ["lpstat", "-p", "Gabriela"],
        ["cancel", "-a", "-x", "Gabriela"],
        ["lpadmin", "-x", "Gabriela"],
        ["lpstat", "-p", "Gabriela"],
    ]
    assert message == "Impresora Gabriela y su configuración fueron eliminadas"


def test_delete_fails_when_cups_keeps_queue(monkeypatch) -> None:
    monkeypatch.setattr(
        admin,
        "run_command",
        lambda _arguments, **_kwargs: CommandResult(0, "", ""),
    )

    try:
        admin.dispatch("delete", ["Gabriela"])
    except Exception as exc:
        assert str(exc) == "CUPS mantuvo la cola después de solicitar su eliminación"
    else:
        raise AssertionError("La eliminación debía fallar si la cola seguía presente")


def test_native_job_origins_extracts_ip_printer_and_time(tmp_path) -> None:
    access_log = tmp_path / "access_log"
    access_log.write_text(
        '10.1.0.225 - - [27/Jul/2026:18:00:04 +0000] '
        '"POST /printers/Zima HTTP/1.1" 200 4696 Print-Job successful-ok\n'
        'localhost - root [27/Jul/2026:18:00:18 +0000] '
        '"POST / HTTP/1.1" 200 1816 CUPS-Get-Devices -\n'
    )

    assert _native_job_origins(access_log) == [
        {
            "printer_name": "Zima",
            "client_ip": "10.1.0.225",
            "created_at": "2026-07-27T18:00:04+00:00",
        }
    ]


def test_native_job_failures_extracts_rejected_request(tmp_path) -> None:
    access_log = tmp_path / "access_log"
    access_log.write_text(
        '192.168.1.199 - - [30/Jul/2026:18:40:09 -0400] '
        '"POST /printers/Estacion-1 HTTP/1.1" 200 527 '
        "Print-Job client-error-bad-request\n"
    )

    assert _native_job_failures(access_log) == [
        {
            "printer_name": "Estacion-1",
            "client_ip": "192.168.1.199",
            "created_at": "2026-07-30T18:40:09-04:00",
            "bytes": 527,
            "result": "client-error-bad-request",
        }
    ]


def test_rename_creates_new_queue_then_removes_old(monkeypatch) -> None:
    commands: list[list[str]] = []
    configured: list[tuple[str, str, str, str]] = []

    def fake_run_command(arguments, **_kwargs):
        commands.append(arguments)
        if arguments == ["lpstat", "-p", "Zima"]:
            return CommandResult(1, "", "no existe")
        if arguments == ["lpstat", "-p", "Gabriela"] and len(commands) > 4:
            return CommandResult(1, "", "no existe")
        return CommandResult(0, "", "")

    monkeypatch.setattr(admin, "run_command", fake_run_command)
    monkeypatch.setattr(
        admin,
        "_configure",
        lambda *args: configured.append(args),
    )

    message = admin.dispatch(
        "rename",
        ["Gabriela", "Zima", "usb://Zebra/TLP2844", "zebra", "epl2", "thermal"],
    )

    assert configured == [("Zima", "usb://Zebra/TLP2844", "zebra", "epl2", "thermal")]
    assert ["cancel", "-a", "-x", "Gabriela"] in commands
    assert ["lpadmin", "-x", "Gabriela"] in commands
    assert message == "Impresora Gabriela renombrada como Zima"


def test_native_job_pages_reads_retained_pdf_metadata(monkeypatch, tmp_path) -> None:
    (tmp_path / "d00026-001").write_bytes(
        b"%PDF /Type /Pages /Count 3 "
        b"/Type /Page /Type /Page /Type /Page"
    )

    assert admin._native_job_pages(tmp_path) == {"26": 3}


def test_expire_stale_jobs_cancels_only_jobs_older_than_limit(monkeypatch) -> None:
    from datetime import UTC, datetime
    from skunk_pc import cups

    calls: list[list[str]] = []

    def fake_run_command(arguments, **kwargs):
        calls.append(arguments)
        if "lpstat" in arguments:
            return CommandResult(
                0,
                (
                    "Estacion-1-2387         unknown          23552   Fri Dec  4 13:00:19 2026\n"
                    "Planchetta-3001         bodega            1024   Tue Dec 15 12:10:00 2026\n"
                    "Planchetta-3002         bodega            1024   Tue Dec 15 12:50:00 2026\n"
                ),
                "",
            )
        return CommandResult(0, "", "")

    monkeypatch.setattr(admin, "run_command", fake_run_command)
    monkeypatch.setattr(
        admin,
        "_cups_datetime",
        lambda value: cups._cups_datetime(value, local_timezone=UTC),
    )

    expired = admin._expire_stale_jobs(
        30, now=datetime(2026, 12, 15, 13, 0, tzinfo=UTC)
    )

    assert expired == ["Estacion-1-2387", "Planchetta-3001"]
    assert ["cancel", "Estacion-1-2387"] in calls
    assert ["cancel", "Planchetta-3002"] not in calls


def test_expire_jobs_rejects_invalid_minutes() -> None:
    import pytest

    for arguments in ([], ["0"], ["abc"], ["99999"], ["30", "1"]):
        with pytest.raises(admin.CupsError):
            admin.dispatch("expire-jobs", arguments)


def test_expire_jobs_is_an_allowed_admin_action() -> None:
    import pytest
    from skunk_pc import cups

    with pytest.raises(cups.CupsError, match="servicio administrativo"):
        cups.run_admin_helper("expire-jobs", "30")


def _fake_usb(root, entries) -> None:
    for name, serial in entries.items():
        device = root / name
        (device / f"{name}:1.0").mkdir(parents=True)
        (device / f"{name}:1.0" / "bInterfaceClass").write_text("07\n")
        if serial is not None:
            (device / "serial").write_text(serial + "\n")
    hub = root / "usb1"
    hub.mkdir()
    (hub / "serial").write_text("0000:00:14.0\n")


def test_connected_usb_printers_reads_sysfs(tmp_path) -> None:
    _fake_usb(tmp_path, {"1-4": "54J170200124", "1-5": None, "1-6": "0.0"})

    serials, without_serial = admin._connected_usb_printers(tmp_path)

    assert serials == {"54J170200124"}
    assert without_serial == 2


def _sharing_environment(monkeypatch, tmp_path, shared: dict[str, bool]):
    calls: list[list[str]] = []
    _fake_usb(tmp_path, {"1-4": "54J170200124"})
    monkeypatch.setattr(admin, "_MISSING_READINGS", {})
    monkeypatch.setattr(
        admin,
        "_configured_devices",
        lambda: {
            "Planchetta": "usb://Zebra%20Technologies/ZTC%20GC420t%20(EPL)?serial=54J170200124",
            "Estacion-1": "usb://Zebra/TLP2844?serial=41J114402245",
            "RedGlobal": "usb://Zebra/TLP2844?serial=0.0",
            "Oficina": "ipp://192.168.1.50/ipp/print",
        },
    )

    def fake_run_command(arguments, **kwargs):
        if arguments[0] == "lpoptions":
            value = "true" if shared[arguments[2]] else "false"
            return CommandResult(0, f"printer-is-shared={value}", "")
        calls.append(arguments)
        return CommandResult(0, "", "")

    monkeypatch.setattr(admin, "run_command", fake_run_command)
    return calls


def test_sync_sharing_hides_disconnected_queues_only_after_repeated_misses(
    monkeypatch, tmp_path
) -> None:
    calls = _sharing_environment(
        monkeypatch,
        tmp_path,
        {"Planchetta": True, "Estacion-1": True, "RedGlobal": True},
    )

    assert admin._sync_sharing(tmp_path) == []
    assert admin._sync_sharing(tmp_path) == []
    assert calls == []

    changes = admin._sync_sharing(tmp_path)

    assert sorted(changes) == ["Estacion-1:oculta", "RedGlobal:oculta"]
    assert ["lpadmin", "-p", "Estacion-1", "-o", "printer-is-shared=false"] in calls
    assert ["lpadmin", "-p", "RedGlobal", "-o", "printer-is-shared=false"] in calls
    assert not any("Planchetta" in call or "Oficina" in call for call in calls)


def test_sync_sharing_shares_connected_queue_immediately(monkeypatch, tmp_path) -> None:
    calls = _sharing_environment(
        monkeypatch,
        tmp_path,
        {"Planchetta": False, "Estacion-1": False, "RedGlobal": False},
    )

    assert admin._sync_sharing(tmp_path) == ["Planchetta:compartida"]
    assert calls == [
        ["lpadmin", "-p", "Planchetta", "-o", "printer-is-shared=true"]
    ]


def test_sync_sharing_is_an_allowed_admin_action() -> None:
    import pytest
    from skunk_pc import cups

    with pytest.raises(cups.CupsError, match="servicio administrativo"):
        cups.run_admin_helper("sync-sharing")
    with pytest.raises(admin.CupsError):
        admin.dispatch("sync-sharing", ["x"])
