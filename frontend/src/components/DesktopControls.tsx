import { type ReactElement } from "react";
import { useMachine } from "@xstate/react";
import { desktopSessionMachine } from "../statecharts/desktopSessionMachine";

export function DesktopControls(): ReactElement | null {
  const [session] = useMachine(desktopSessionMachine);
  if (!session.matches("retrying") || session.context.instanceId === null) {
    return null;
  }
  return (
    <p className="desktop-connection-status" role="status">
      Reconnecting. If the app stopped, open its app icon.
    </p>
  );
}
