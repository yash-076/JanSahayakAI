import { createContext, useContext, useEffect, useState } from 'react';
import { api } from '../api';
import { useLang } from './LangContext';

const AuthContext = createContext(null);
export const useAuth = () => useContext(AuthContext);

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null);
  const [loading, setLoading] = useState(true);
  useEffect(() => {
    const expire = () => { sessionStorage.removeItem('jansahayak.session'); setUser(null); };
    window.addEventListener('jansahayak.session-expired', expire);
    if (sessionStorage.getItem('jansahayak.session')) {
      api.session().then(setUser).catch(expire).finally(() => setLoading(false));
    } else setLoading(false);
    return () => window.removeEventListener('jansahayak.session-expired', expire);
  }, []);
  const login = async (code, staff) => {
    const result = await (staff ? api.signInStaff(code) : api.signInTelegram(code));
    sessionStorage.setItem('jansahayak.session', result.token);
    setUser({ role: result.role });
  };
  const logout = async () => {
    try { await api.logout(); } finally {
      sessionStorage.removeItem('jansahayak.session');
      setUser(null);
    }
  };
  return <AuthContext.Provider value={{ user, loading, login, logout }}>{children}</AuthContext.Provider>;
}

export function AuthGate({ role, children }) {
  const { user, loading, login, logout } = useAuth();
  const { t } = useLang();
  const [code, setCode] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  if (loading) return <main className="workspace-content"><p role="status">{t('Checking your session…','प्रवेश जांच रहे हैं…')}</p></main>;
  if (user?.role === role) return children;
  return <main className="workspace-content citizen-content">
    <section className="panel" style={{maxWidth: 620, margin: '3rem auto'}}>
      <h1>{role === 'staff' ? t('Staff sign-in','कर्मचारी प्रवेश') : t('Sign in to your complaints','अपनी शिकायतों के लिए प्रवेश करें')}</h1>
      <p>{role === 'staff'
        ? t('Enter the staff access key provided by your administrator.','प्रशासक द्वारा दी गई कर्मचारी प्रवेश कुंजी दर्ज करें।')
        : t('Send /login to your JanSahayak Telegram bot. Paste its one-use code below within five minutes. The same Telegram account opens your complaints on the website.','JanSahayak Telegram बॉट को /login भेजें। पांच मिनट के अंदर मिला एक बार का कोड यहां डालें। उसी Telegram खाते की शिकायतें वेबसाइट पर खुलेंगी।')}</p>
      {user ? <button className="btn btn-outline" onClick={() => logout().catch(e => setError(e.message))}>{t('Sign out to switch accounts','खाता बदलने के लिए बाहर निकलें')}</button> :
      <form onSubmit={async e => {
        e.preventDefault(); setBusy(true); setError('');
        try { await login(code.trim(), role === 'staff'); setCode(''); }
        catch (e) { setError(e.message); }
        finally { setBusy(false); }
      }}>
        <label className="field-label" htmlFor="private-login-code">{role === 'staff' ? t('Staff access key','कर्मचारी प्रवेश कुंजी') : t('Telegram sign-in code','Telegram प्रवेश कोड')}</label>
        <input id="private-login-code" type="password" autoComplete="off" required minLength={20} maxLength={128} value={code} onChange={e => setCode(e.target.value)} style={{width:'100%', marginBottom:'1rem'}} />
        <button className="btn btn-primary" disabled={busy}>{busy ? t('Signing in…','प्रवेश हो रहा है…') : t('Sign in','प्रवेश करें')}</button>
      </form>}
      {error && <p role="alert">{error}</p>}
      <p><a href="/">{t('Choose portal','पोर्टल चुनें')}</a></p>
    </section>
  </main>;
}
