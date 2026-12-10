import { Cloud, LogIn, LogOut, ShieldCheck } from "lucide-react";
import { UserProfile } from "../services/api";

interface HeaderProps {
  user: UserProfile | null;
  onLogin: () => void;
  onLogout: () => void;
  authBusy: boolean;
}

export function Header({ user, onLogin, onLogout, authBusy }: HeaderProps) {
  return (
    <header className="topbar">
      <div className="brand">
        <div className="brand-icon">
          <Cloud size={22} />
        </div>
        <div>
          <h1>PhotoVault</h1>
          <p className="brand-sub">AWS S3 &amp; Lambda &harr; GCP Cloud Run &amp; Firestore</p>
        </div>
      </div>

      <div className="header-actions">
        <span className="pill pill-entra" title="Authentication powered by Microsoft Entra ID">
          <ShieldCheck size={14} />
          Entra ID
        </span>

        {user ? (
          <div className="user-chip">
            <div className="user-meta">
              <span className="user-name">{user.name}</span>
              <span className="user-email">{user.email}</span>
            </div>
            <button className="btn btn-ghost" onClick={onLogout} disabled={authBusy}>
              <LogOut size={16} />
              Sign out
            </button>
          </div>
        ) : (
          <button className="btn btn-primary" onClick={onLogin} disabled={authBusy}>
            <LogIn size={16} />
            Sign in with Microsoft
          </button>
        )}
      </div>
    </header>
  );
}
