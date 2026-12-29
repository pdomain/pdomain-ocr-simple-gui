import type { ComponentProps } from "react";
import { Button } from "@pdomain/pdomain-ui/primitives";

interface BusyButtonProps extends Omit<
  ComponentProps<typeof Button>,
  "disabled" | "onClick"
> {
  readonly busy: boolean;
  readonly onClick: () => void;
}

/**
 * A button that ignores clicks while its request runs. It is not `disabled`,
 * because the browser takes the keyboard focus away from a disabled button.
 */
export function BusyButton({ busy, onClick, ...props }: BusyButtonProps) {
  return (
    <Button
      {...props}
      aria-disabled={busy}
      className={busy ? "disabled" : undefined}
      onClick={() => {
        if (!busy) onClick();
      }}
    />
  );
}
