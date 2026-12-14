import { useEffect, useRef, useState } from "react";
import { needsRecognition } from "./interviewResume";
import type { SavedResume } from "./jobInterview";
import "./resumeCabinet.css";

export function FolderIcon() {
  return <svg aria-hidden="true" width="21" height="21" viewBox="0 0 24 24" fill="none" stroke="currentColor"
    strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round">
    <path d="M3 18V6a2 2 0 0 1 2-2h5l2 3h7a2 2 0 0 1 2 2v1M3 18l2-7h17l-2 7a2 2 0 0 1-2 1.5H5A2 2 0 0 1 3 18Z" />
  </svg>;
}

function Folder({ format }: { format: string }) {
  return <span className="cabinet-folder" aria-hidden="true">
    <span className="cabinet-paper" />
    <span className="cabinet-cover">{format}</span>
  </span>;
}

function formatOf(item: SavedResume) {
  return item.document ? "简历" : item.name.match(/\.(pdf|docx|txt)$/i)?.[1].toUpperCase() ?? "简历";
}

export function ResumeCabinet({ resumes, onClose, onImport, onUpload, onDelete }: {
  resumes: SavedResume[];
  onClose: () => void;
  onImport: (resume: SavedResume) => void;
  onUpload: () => void;
  onDelete: (resume: SavedResume) => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [selection, setSelection] = useState("");
  const [query, setQuery] = useState("");
  const [error, setError] = useState("");
  const items = resumes.filter(({ name, target }) =>
    [name, target.position, target.city].join(" ").toLowerCase().includes(query.trim().toLowerCase()));
  const selected = items.find((item) => item.id === selection) ?? items[0];
  useEffect(() => {
    const element = dialog.current!;
    element.showModal();
    return () => element.close();
  }, []);

  function remove(item: SavedResume) {
    if (!window.confirm("确定从当前浏览器删除「" + item.name + "」吗？简历修改智能体中的同一份简历也会被删除。")) return;
    try {
      onDelete(item);
      setError("");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "删除失败，请重试。");
    }
  }

  return <dialog ref={dialog} className="interview-dialog resume-cabinet" aria-labelledby="cabinet-title" onCancel={onClose}>
    <header>
      <span className="cabinet-icon"><FolderIcon /></span>
      <div>
        <h2 id="cabinet-title">我的简历柜</h2>
        <p>当前浏览器 · 共 {resumes.length} 份简历</p>
      </div>
      <button className="interview-dialog-close" type="button" aria-label="关闭简历柜" onClick={onClose}>×</button>
    </header>
    {resumes.length === 0 ? <div className="cabinet-empty">
      <Folder format="简历" />
      <strong>简历柜还是空的</strong>
      <p>上传 PDF、DOCX 或 TXT，识别后会自动保存并填表。</p>
      <button type="button" className="primary" onClick={onUpload}>上传第一份简历</button>
    </div> : <>
      <div className="cabinet-content">
        <div className="cabinet-drawer">
          <input type="search" placeholder="搜索文件名、岗位或城市" aria-label="搜索简历"
            value={query} onChange={(event) => setQuery(event.target.value)} />
          <div className="cabinet-shelves" role="group" aria-label="已保存的简历">
            {items.map((item) => <button type="button" key={item.id} className="cabinet-file"
              aria-pressed={item.id === selected?.id} title={item.name} onClick={() => setSelection(item.id)}>
              <Folder format={formatOf(item)} />
              <strong>{item.name}</strong>
              <small>{[!item.document && item.target.position, item.target.city].filter(Boolean).join(" · ")
                || (item.document ? "在线编辑" : "本地上传")}</small>
            </button>)}
          </div>
          {!items.length && <p className="cabinet-no-results">没有匹配的简历，请换个关键词。</p>}
        </div>
        {selected && <section className="cabinet-preview" key={selected.id} aria-label="简历预览">
          <div><strong>{selected.name}</strong>
            <button type="button" className="text-button" onClick={() => remove(selected)}>删除</button>
          </div>
          <p tabIndex={0}>{selected.text || selected.target.experience || "暂无简历正文"}</p>
        </section>}
      </div>
      {error && <p role="alert" className="error">{error}</p>}
      <footer>
        <p>{selected && (needsRecognition(selected)
          ? "确认后将正文发送至识别服务，自动填写岗位信息。"
          : "使用已识别的信息自动填表，无需重新上传。")}</p>
        <button type="button" className="primary" disabled={!selected} onClick={() => onImport(selected)}>自动导入并填表</button>
      </footer>
    </>}
  </dialog>;
}
