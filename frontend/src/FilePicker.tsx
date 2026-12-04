import type { ComponentPropsWithRef } from "react";
import "./filePicker.css";

type FilePickerProps = Pick<ComponentPropsWithRef<"input">,
  "accept" | "aria-describedby" | "disabled" | "id" | "onChange" | "ref" | "required"> & {
  fileName?: string;
  chooseLabel?: string;
};

export function FilePicker({ fileName, chooseLabel = "选择文件", ...inputProps }: FilePickerProps) {
  return <span className="file-picker">
    <input {...inputProps} className="file-picker-input" type="file" title={fileName} />
    <span className="file-picker-action" aria-hidden="true">
      <span>＋</span>{fileName ? "更换文件" : chooseLabel}
    </span>
    <span className="file-picker-name" data-selected={fileName ? "true" : undefined}
      aria-hidden="true">{fileName || "未选择文件"}</span>
  </span>;
}
