import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { useNavigate } from "react-router";
import { DemoApiError, demoRequest } from "./demoApi";
import type { DemoAccount } from "./demoApi";
import { ProfileDemo } from "./ProfileDemo";

export function App() {
  const navigate = useNavigate();
  const [account, setAccount] = useState<DemoAccount | null>(null);
  const [loading, setLoading] = useState(true);
  const [registering, setRegistering] = useState(false);
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [rememberLogin, setRememberLogin] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    void demoRequest<DemoAccount>("/me", "GET", undefined, controller.signal)
      .then(setAccount)
      .catch((reason) => {
        if (!controller.signal.aborted && !(reason instanceof DemoApiError && reason.status === 401)) {
          setError("无法连接学习服务，请稍后重试。");
        }
      })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, []);

  function returnToLogin() {
    setAccount(null);
    navigate("/", { replace: true });
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const credentials = { username: username.trim(), password };
      await demoRequest<void>(registering ? "/register" : "/login", "POST",
        registering ? credentials : { ...credentials, remember_login: rememberLogin });
      setPassword("");
      if (registering) {
        setRegistering(false);
        setNotice("注册成功，请使用刚创建的账号登录。");
      } else {
        const signedIn = await demoRequest<DemoAccount>("/me");
        setAccount(signedIn);
        navigate(signedIn.interview?.profile ? "/profile" : "/onboarding", { replace: true });
      }
    } catch (reason) {
      setError(reason instanceof DemoApiError ? reason.message : "无法连接学习服务，请重试。");
    } finally {
      setBusy(false);
    }
  }

  if (account) {
    return <ProfileDemo key={account.username} account={account} onSignOut={async () => {
      await demoRequest<void>("/logout", "POST");
      returnToLogin();
    }} onSessionExpired={returnToLogin} />;
  }

  return (
    <main className="auth-page">
      <div className="color-ribbon" aria-hidden="true" />
      <header className="auth-header">
        <div className="brand"><span className="mark" aria-hidden="true">E</span>EduPloit</div>
      </header>
      <div className="auth-content">
        <div className="auth-intro">
          <h1>把知识学懂，<br /><span>把想法做出来。</span></h1>
          <p>在同一个工作台学习课程、练习英语和算法，也可以把想法做成课件、图片或视频。</p>
        </div>
        <section className="card auth-card" aria-labelledby="auth-title">
          <h2 id="auth-title">{registering ? "创建账号" : "登录 EduPloit"}</h2>
          {loading ? <p role="status" className="profile-muted">正在检查登录状态…</p> : (
            <form onSubmit={submit}>
              {error && <p className="error" role="alert">{error}</p>}
              {notice && <p className="profile-muted" role="status">{notice}</p>}
              <label className="input-group">用户名
                <input value={username} onChange={(event) => setUsername(event.target.value)} autoComplete="username"
                  required disabled={busy} minLength={3} maxLength={32} pattern="[\p{L}\p{N}_.\-]{3,32}"
                  title="3 至 32 个字母、汉字、数字、点、下划线或连字符" />
              </label>
              <label className="input-group">密码
                <input type="password" value={password} onChange={(event) => setPassword(event.target.value)}
                  autoComplete={registering ? "new-password" : "current-password"} required disabled={busy} minLength={8} maxLength={128} />
              </label>
              {!registering && <label className="remember-login">
                <input type="checkbox" checked={rememberLogin} disabled={busy}
                  onChange={(event) => setRememberLogin(event.target.checked)} />
                <span>记住密码</span>
              </label>}
              <div className="actions auth-actions">
                <button className="primary" type="submit" disabled={busy}>{registering ? "注册" : "登录"}</button>
                <button className="text-button" type="button" disabled={busy} onClick={() => {
                  setRegistering(!registering);
                  setPassword("");
                  setError("");
                  setNotice("");
                }}>{registering ? "已有账号，去登录" : "创建账号"}</button>
              </div>
            </form>
          )}
        </section>
      </div>
    </main>
  );
}
