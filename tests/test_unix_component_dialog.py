"""Native selection and cancellation at the macOS uninstall dialog boundary."""

from collections.abc import Callable
from pathlib import Path
from typing import Never

import pytest

from installer.unix import native


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        ("Shared uv (already present)\nOCR model cache\n", frozenset({"uv", "models"})),
        ("cancelled\n", frozenset({"models"})),
        ("\n", frozenset()),
    ],
)
async def test_macos_removal_choices_preserve_cancel_and_default(
    monkeypatch: pytest.MonkeyPatch, answer: str, expected: frozenset[str]
) -> None:
    commands: list[list[str]] = []

    async def choose(command: list[str], output: Callable[[str], None]) -> str:
        del output
        commands.append(command)
        return answer

    monkeypatch.setattr(native, "execute", choose)
    monkeypatch.setattr(
        native,
        "removal_components",
        lambda: {"uv": "Shared uv (already present)", "models": "OCR model cache"},
    )

    assert await native._mac_removal_selection(frozenset({"models"})) == expected
    assert 'default items {"OCR model cache"}' in commands[0][2]
    await native._mac_removal_selection(frozenset())
    assert "default items {}" in commands[1][2]


@pytest.mark.asyncio
async def test_macos_shared_removal_cancel_returns_to_choices(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    steps = iter(["Options", "Uninstall", "shared-warning", "Cancel"])

    async def dialog(command: list[str], output: Callable[[str], None]) -> str:
        del output
        step = next(steps)
        if step == "shared-warning":
            assert "These components can also be used by other projects" in command[2]
            assert 'default button "Cancel"' in command[2]
            raise native.NativeCommandError(1, "User canceled. (-128)")
        return f"button returned:{step}"

    async def choose(selected: frozenset[str]) -> frozenset[str]:
        assert not selected
        return frozenset({"python"})

    async def unexpected_progress(*_command: str) -> Never:
        pytest.fail("Cancelling the shared warning must not start removal")

    monkeypatch.setattr(native, "_mac_removal_selection", choose)
    monkeypatch.setattr(native, "execute", dialog)
    monkeypatch.setattr(native.asyncio, "create_subprocess_exec", unexpected_progress)
    await native.mac_dialog(tmp_path, removing=True)
    assert next(steps, None) is None
