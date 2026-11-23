import { act, cleanup, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { apiFetch } from "../../api/apiFetch";
import { DesktopControls } from "../DesktopControls";

vi.mock("../../api/apiFetch", () => ({ apiFetch: vi.fn() }));

afterEach(() => {
  cleanup();
  vi.resetAllMocks();
  vi.unstubAllGlobals();
});

it("keeps the desktop session connected without an in-app Quit button", async () => {
  class DesktopSocket {
    static active: DesktopSocket | undefined;
    onclose: (() => void) | null = null;
    close() {}
    constructor() {
      DesktopSocket.active = this;
    }
  }
  vi.stubGlobal("WebSocket", DesktopSocket);
  vi.mocked(apiFetch).mockResolvedValue(
    Response.json({ managed: true, instance_id: "a".repeat(32) }),
  );

  render(<DesktopControls />);

  await waitFor(() => expect(DesktopSocket.active).toBeDefined());
  expect(screen.queryByRole("button", { name: /quit/i })).toBeNull();
  act(() => DesktopSocket.active?.onclose?.());
  expect(screen.getByRole("status")).toHaveTextContent("Reconnecting");
});
