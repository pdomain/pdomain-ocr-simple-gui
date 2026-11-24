import type {
  ChosenSource,
  RuntimeProfile,
} from "../statecharts/jobCreationTypes";
import { SourcePicker } from "./SourcePicker";
import type { SourcePickerProps } from "./SourcePicker";

type JobSourceSelectionProps = Pick<
  SourcePickerProps,
  | "uploadError"
  | "resetToken"
  | "uploadMaxBytes"
  | "onFilesSelected"
  | "onPathChosen"
  | "onClear"
> & {
  readonly profile: RuntimeProfile["kind"];
  readonly sourceKind: ChosenSource["kind"] | null;
  readonly uploading: boolean;
  readonly recentPaths: SourcePickerProps["recentPaths"];
};

export function JobSourceSelection({
  profile,
  sourceKind,
  uploading,
  recentPaths,
  ...pickerProps
}: JobSourceSelectionProps) {
  if (profile === "managed-server") {
    return <SourcePicker {...pickerProps} allowDrop allowPathInput={false} />;
  }

  if (profile === "local-container") {
    const showUpload = sourceKind !== "path" || uploading;
    const showPath =
      sourceKind === "path" || (sourceKind === null && !uploading);
    return (
      <>
        {showUpload && (
          <>
            <h3 className="heading-13">Upload</h3>
            <SourcePicker {...pickerProps} allowDrop allowPathInput={false} />
          </>
        )}
        {showPath && (
          <>
            <h3 className="heading-13">Existing folder or zip</h3>
            <SourcePicker
              {...pickerProps}
              allowDrop={false}
              allowPathInput
              pathHint="Paths refer to the container filesystem (bind-mount your scans dir if needed)."
              recentPaths={recentPaths}
            />
          </>
        )}
      </>
    );
  }

  return (
    <SourcePicker
      {...pickerProps}
      allowDrop
      allowPathInput
      pathHint="Folder, image, or zip path on this machine."
      recentPaths={recentPaths}
    />
  );
}
