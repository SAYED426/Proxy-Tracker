"""Command line interface."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC

import typer
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from .chains import CHAINS, resolve_chain
from .config import settings
from .service import (
    add_to_watchlist,
    diff_versions,
    list_tracked_proxies,
    list_watchlist,
    pool,
    remove_from_watchlist,
    scan_proxy,
)

app = typer.Typer(
    name="proxy-tracker",
    help="Track every historical implementation of an upgradeable proxy.",
    no_args_is_help=True,
    add_completion=False,
)
console = Console()

STYLE_ADDED = "green"
STYLE_REMOVED = "red"
STYLE_MUTED = "dim"


async def _run(coro):
    """Run a coroutine and release the RPC pool in the same event loop.

    Closing the pool from a *different* loop (as a naive ``finally`` block
    would) raises "Event loop is closed" because the httpx transports are
    bound to the loop that created them.
    """
    try:
        return await coro
    finally:
        await pool.close()


def _fmt_ts(ts: int | None) -> str:
    if not ts:
        return "-"
    from datetime import datetime

    return datetime.fromtimestamp(ts, tz=UTC).strftime("%Y-%m-%d %H:%M")


@app.command("chains")
def cmd_chains() -> None:
    """List supported chains."""
    table = Table(title="Supported chains", show_lines=False)
    table.add_column("ID", style="cyan")
    table.add_column("Name")
    table.add_column("Ticker")
    table.add_column("Explorer")
    for c in sorted(CHAINS.values(), key=lambda x: x.id):
        table.add_row(str(c.id), c.name, c.currency, c.explorer)
    console.print(table)


@app.command("scan")
def cmd_scan(
    chain: str = typer.Argument(..., help="Chain id, slug or name (e.g. 1, ethereum, arbitrum)."),
    address: str = typer.Argument(..., help="Proxy address."),
    refresh: bool = typer.Option(False, "--refresh", help="Ignore the cache and re-scan."),
    as_json: bool = typer.Option(False, "--json", help="Emit raw JSON."),
) -> None:
    """Detect a proxy and print its implementation history."""
    report = asyncio.run(_run(_scan(chain, address, refresh)))
    if as_json:
        console.print_json(json.dumps(report.to_dict()))
        return
    _render_report(report)


async def _scan(chain: str, address: str, refresh: bool):
    chain_obj = resolve_chain(chain)
    return await scan_proxy(chain_obj, address, refresh=refresh)


def _render_report(report) -> None:
    p = report.proxy
    h = report.history

    header = Text()
    header.append(f"{report.address}\n", style="bold cyan")
    header.append(f"{report.chain_id} · {p.label}\n")
    header.append("upgradeable: ", style=STYLE_MUTED)
    header.append("yes" if p.is_upgradeable else "no",
                  style="green" if p.is_upgradeable else "yellow")
    console.print(Panel(header, title="Proxy", border_style="cyan"))

    facts = Table.grid(padding=(0, 2))
    facts.add_column(style=STYLE_MUTED)
    facts.add_column()
    facts.add_row("kind", p.kind)
    facts.add_row("implementation slot", p.slot or "-")
    facts.add_row("current implementation", p.implementation or "-")
    facts.add_row("admin", p.admin or "-")
    facts.add_row("beacon", p.beacon or "-")
    facts.add_row("runtime code size", f"{p.code_size} bytes")
    facts.add_row("history method", h.method)
    facts.add_row("deployment block", str(h.deployment_block or "?"))
    facts.add_row("upgrades found", str(h.upgrade_count))
    console.print(facts)

    if h.versions:
        table = Table(
            title="Implementation history",
            header_style="bold",
            show_lines=True,
        )
        table.add_column("#", style=STYLE_MUTED, width=4)
        table.add_column("Implementation", style="cyan", min_width=44)
        table.add_column("Block", justify="right", width=10)
        table.add_column("Timestamp", width=17)
        table.add_column("Event", width=24)
        table.add_column("Tx", width=12)
        table.add_column("Source", width=16)
        for i, v in enumerate(h.versions):
            table.add_row(
                str(i),
                v.address + ("  (current)" if v.is_current else ""),
                str(v.block_number),
                _fmt_ts(v.block_timestamp),
                v.event or "-",
                (v.tx_hash or "-")[:10] + "…",
                v.source,
            )
        console.print(table)

    if report.warnings:
        console.print(Panel(
            "\n".join(f"• {w}" for w in report.warnings),
            title="Notes",
            border_style="yellow",
        ))


@app.command("diff")
def cmd_diff(
    chain: str = typer.Argument(..., help="Chain id, slug or name."),
    before: str = typer.Argument(..., help="Earlier implementation address."),
    after: str = typer.Argument(..., help="Later implementation address."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Diff two implementation contracts."""
    chain_obj = resolve_chain(chain)
    result = asyncio.run(_run(diff_versions(chain_obj.id, before, after)))

    if as_json:
        console.print_json(json.dumps(result.to_dict()))
        return

    summary = Table.grid(padding=(0, 2))
    summary.add_column(style=STYLE_MUTED)
    summary.add_column()
    summary.add_row("before", f"{result.before.address}  ({result.before.contract_name or 'unverified'})")
    summary.add_row("after", f"{result.after.address}  ({result.after.contract_name or 'unverified'})")
    summary.add_row("code changed", "yes" if result.code_changed else "no")
    summary.add_row(
        "before size", f"{result.before.code_size} bytes  {result.before.code_hash[:18] if result.before.code_hash else ''}"
    )
    summary.add_row(
        "after size", f"{result.after.code_size} bytes  {result.after.code_hash[:18] if result.after.code_hash else ''}"
    )
    console.print(Panel(summary, title="Bytecode", border_style="cyan"))

    sel = Table(title="Function selectors", header_style="bold")
    sel.add_column("Change", width=10)
    sel.add_column("Selector")
    for s in result.added_selectors:
        sel.add_row("[green]added[/green]", s)
    for s in result.removed_selectors:
        sel.add_row("[red]removed[/red]", s)
    if not result.added_selectors and not result.removed_selectors:
        sel.add_row("[dim]none[/dim]", "selector sets are identical")
    console.print(sel)

    if result.abi_diff:
        abi = result.abi_diff
        t = Table(title="ABI", header_style="bold")
        t.add_column("Change", width=12)
        t.add_column("Entries", overflow="fold")
        t.add_row("[green]added fn[/green]", "\n".join(abi.added_functions) or "-")
        t.add_row("[red]removed fn[/red]", "\n".join(abi.removed_functions) or "-")
        t.add_row("[yellow]changed fn[/yellow]", "\n".join(c["signature"] for c in abi.changed_functions) or "-")
        t.add_row("[green]added ev[/green]", "\n".join(abi.added_events) or "-")
        t.add_row("[red]removed ev[/red]", "\n".join(abi.removed_events) or "-")
        console.print(t)

    if result.storage_layout:
        sd = result.storage_layout.get("diff", {})
        t = Table(title="Storage layout", header_style="bold")
        t.add_column("Change", width=12)
        t.add_column("Entries", overflow="fold")
        t.add_row("[green]added[/green]", "\n".join(sd.get("added", [])) or "-")
        t.add_row("[red]removed[/red]", "\n".join(sd.get("removed", [])) or "-")
        t.add_row(
            "[yellow]moved[/yellow]",
            "\n".join(m["label"] for m in sd.get("moved", [])) or "-",
        )
        t.add_row(
            "[yellow]retyped[/yellow]",
            "\n".join(r["label"] for r in sd.get("retyped", [])) or "-",
        )
        t.add_row("[dim]unchanged[/dim]", str(sd.get("unchanged", 0)))
        console.print(t)

    if result.risk_notes:
        console.print(Panel(
            "\n".join(f"• {n}" for n in result.risk_notes),
            title="Risk notes",
            border_style="red",
        ))
    if result.warnings:
        console.print(Panel(
            "\n".join(f"• {w}" for w in result.warnings),
            title="Notes",
            border_style="yellow",
        ))


@app.command("watch")
def cmd_watch(
    chain: str = typer.Argument(..., help="Chain id, slug or name."),
    address: str = typer.Argument(..., help="Proxy address."),
    label: str = typer.Option("", "--label", "-l", help="Human readable name."),
    note: str = typer.Option("", "--note", "-n", help="Free-form note."),
) -> None:
    """Add a proxy to the watchlist."""
    chain_obj = resolve_chain(chain)
    created = asyncio.run(_run(add_to_watchlist(chain_obj.id, address, label, note)))
    console.print(
        f"[green]added[/green] {chain_obj.name} {address}" if created
        else f"[yellow]already watched[/yellow] {chain_obj.name} {address}"
    )


@app.command("unwatch")
def cmd_unwatch(
    chain: str = typer.Argument(...),
    address: str = typer.Argument(...),
) -> None:
    """Remove a proxy from the watchlist."""
    chain_obj = resolve_chain(chain)
    removed = asyncio.run(_run(remove_from_watchlist(chain_obj.id, address)))
    console.print(
        "[green]removed[/green]" if removed else "[yellow]not in watchlist[/yellow]"
    )


async def _collect_lists() -> tuple[list, list]:
    return await list_watchlist(), await list_tracked_proxies()


@app.command("list")
def cmd_list() -> None:
    """Show the watchlist and every proxy scanned so far."""
    watch, tracked = asyncio.run(_run(_collect_lists()))

    t = Table(title="Watchlist", header_style="bold")
    t.add_column("Chain", style="cyan")
    t.add_column("Address")
    t.add_column("Label")
    t.add_column("Note", overflow="fold")
    for w in watch:
        t.add_row(str(w["chain_id"]), w["address"], w["label"], w["note"])
    console.print(t)

    t2 = Table(title="Tracked proxies", header_style="bold")
    t2.add_column("Chain", style="cyan")
    t2.add_column("Address")
    t2.add_column("Kind")
    t2.add_column("Implementation")
    t2.add_column("Upgrades", justify="right")
    t2.add_column("Last scanned")
    for p in tracked:
        t2.add_row(
            str(p["chain_id"]),
            p["address"],
            p["kind"],
            p["implementation"] or "-",
            str(p["upgrade_count"]),
            (p["last_scanned"] or "")[:19].replace("T", " "),
        )
    console.print(t2)


@app.command("serve")
def cmd_serve(
    host: str = typer.Option("", "--host", help="Bind address (default from .env)."),
    port: int = typer.Option(0, "--port", help="Bind port (default from .env)."),
    reload: bool = typer.Option(False, "--reload", help="Auto-reload on code changes."),
) -> None:
    """Start the web dashboard."""
    import uvicorn

    bind_host = host or settings.host
    bind_port = port or settings.port
    console.print(f"[bold cyan]proxy-tracker[/bold cyan] → http://{bind_host}:{bind_port}")
    uvicorn.run(
        "proxy_tracker.api:app",
        host=bind_host,
        port=bind_port,
        reload=reload,
        log_level=settings.log_level,
    )


@app.command("config")
def cmd_config() -> None:
    """Show the resolved configuration."""
    console.print(Panel(
        f"database     : {settings.database_url}\n"
        f"rpc timeout  : {settings.rpc_timeout}s\n"
        f"rpc retries  : {settings.rpc_max_retries}\n"
        f"log chunk    : {settings.log_chunk_size}\n"
        f"explorer key : {'set' if settings.explorer_api_key else 'not set'}",
        title="Configuration",
        border_style="cyan",
    ))


@app.command("scan-watchlist")
def cmd_scan_watchlist() -> None:
    """Re-scan every proxy in the watchlist and report upgrade deltas."""
    watch = asyncio.run(list_watchlist())

    async def run() -> list:
        out = []
        for w in watch:
            try:
                report = await scan_proxy(w["chain_id"], w["address"], refresh=True)
                out.append(report)
            except Exception as exc:  # noqa: BLE001
                console.print(f"[red]scan failed[/red] {w['address']}: {exc}")
        return out

    reports = asyncio.run(_run(run()))
    t = Table(title="Watchlist scan", header_style="bold")
    t.add_column("Chain", style="cyan")
    t.add_column("Address")
    t.add_column("Kind")
    t.add_column("Upgrades", justify="right")
    t.add_column("Current implementation")
    for r in reports:
        t.add_row(
            str(r.chain_id),
            r.address,
            r.proxy.kind,
            str(r.history.upgrade_count),
            r.current_implementation or "-",
        )
    console.print(t)


def main() -> None:
    app()


if __name__ == "__main__":
    main()
