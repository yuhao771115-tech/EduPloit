import { useEffect, useId, useRef } from "react";
import type { Career } from "./jobInterview";

export function InterviewCareerPicker({ careers, loading, error, onClose, onRefresh, onImport }: {
  careers: Career[];
  loading: boolean;
  error: string;
  onClose: () => void;
  onRefresh: () => void;
  onImport: (career: Career) => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const title = useId();
  useEffect(() => {
    const element = dialog.current!;
    element.showModal();
    return () => element.close();
  }, []);

  return <dialog ref={dialog} className="interview-dialog interview-career-picker" aria-labelledby={title} onCancel={onClose}>
    <header>
      <div>
        <h2 id={title}>画像推荐岗位</h2>
        <p>点击岗位标签，将推荐信息填入面试表单。</p>
      </div>
      <button type="button" className="interview-dialog-close" aria-label="关闭岗位推荐" onClick={onClose}>×</button>
    </header>
    <div className="interview-career-content">
      {loading && <p className="interview-career-feedback" role="status">正在根据学习画像推荐岗位…</p>}
      {error && <p className="interview-career-feedback error" role="alert">{error}</p>}
      {!loading && !error && !careers.length && <p className="interview-career-feedback">暂无岗位推荐，可以重新生成。</p>}
      {careers.length > 0 && <ul className="interview-career-options" aria-label="推荐岗位">
        {careers.map((career) => <li key={career.position}>
          <button type="button" aria-label={`填入岗位 ${career.position}`} disabled={loading} onClick={() => onImport(career)}>
            <strong>{career.position}</strong>
            {(career.major || career.level) && <small>{[career.major, career.level].filter(Boolean).join(" · ")}</small>}
            <span className="interview-career-reason">{career.reason}</span>
            {career.focus && <small>练习重点 · {career.focus}</small>}
          </button>
        </li>)}
      </ul>}
    </div>
    <footer>
      <button type="button" className="secondary" disabled={loading} onClick={onRefresh}>重新推荐</button>
    </footer>
  </dialog>;
}
