import { useState } from 'react'
import { Navigate, useLocation, useNavigate } from 'react-router-dom'
import { useAuth } from '../context/AuthContext'
import { DEMO_ACCOUNTS } from '../mock/api'
import Icon from '../components/Icon'

export default function LoginPage() {
  const { user, login } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()

  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [showPassword, setShowPassword] = useState(false)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)

  if (user) return <Navigate to="/chat" replace />

  async function handleSubmit(event) {
    event.preventDefault()
    setError('')
    setLoading(true)
    try {
      await login(email, password)
      const from = location.state?.from
      const target = from && from !== '/login' ? from : '/chat'
      navigate(target, { replace: true })
    } catch (err) {
      setError(err.message || 'Connexion impossible. Réessayez.')
    } finally {
      setLoading(false)
    }
  }

  function fillDemoAccount(account) {
    setEmail(account.email)
    setPassword(account.password)
    setError('')
  }

  return (
    <div className="login-shell">
      <section className="login-brand">
        <div className="brand-top">
          <div className="brand-mark">
            <Icon name="spark" size={20} />
          </div>
          <div>
            <strong>RAG Université</strong>
            <span>Assistant documentaire</span>
          </div>
        </div>

        <div className="brand-hero">
          <h1>
            Interrogez les <span>mémoires</span> de l'université.
          </h1>
          <p>
            Un assistant qui retrouve les passages pertinents dans les mémoires et
            articles, puis répond avec ses sources.
          </p>
          <ul className="feature-list">
            <li>
              <span className="feature-dot">
                <Icon name="check" size={12} />
              </span>
              Recherche sémantique dans les PDF indexés
            </li>
            <li>
              <span className="feature-dot">
                <Icon name="check" size={12} />
              </span>
              Citations : filière, encadrant et page
            </li>
            <li>
              <span className="feature-dot">
                <Icon name="check" size={12} />
              </span>
              Historique de vos conversations
            </li>
          </ul>
        </div>

        <p className="brand-foot">Projet universitaire · Système RAG</p>
      </section>

      <section className="login-form-side">
        <div className="login-card">
          <div className="eyebrow">
            <Icon name="lock" size={13} />
            Espace sécurisé
          </div>
          <h1>Connexion</h1>
          <p>Accédez à l'assistant et retrouvez vos échanges.</p>

          {error && (
            <div className="form-error" role="alert">
              <Icon name="alert" size={15} />
              <span>{error}</span>
            </div>
          )}

          <form onSubmit={handleSubmit}>
            <div className="field">
              <label htmlFor="email">Adresse email</label>
              <div className="input-wrap">
                <span className="icon">
                  <Icon name="users" size={16} />
                </span>
                <input
                  id="email"
                  type="email"
                  autoComplete="email"
                  placeholder="prenom.nom@university.dz"
                  value={email}
                  onChange={(event) => setEmail(event.target.value)}
                  required
                />
              </div>
            </div>

            <div className="field">
              <label htmlFor="password">Mot de passe</label>
              <div className="input-wrap">
                <span className="icon">
                  <Icon name="lock" size={16} />
                </span>
                <input
                  id="password"
                  type={showPassword ? 'text' : 'password'}
                  autoComplete="current-password"
                  placeholder="Votre mot de passe"
                  value={password}
                  onChange={(event) => setPassword(event.target.value)}
                  required
                />
                <button
                  type="button"
                  className="eye-btn"
                  onClick={() => setShowPassword((value) => !value)}
                >
                  {showPassword ? 'Masquer' : 'Afficher'}
                </button>
              </div>
            </div>

            <button
              type="submit"
              className="primary login-submit"
              disabled={loading}
            >
              {loading ? (
                <>
                  <span className="spinner" />
                  Connexion…
                </>
              ) : (
                <>
                  Se connecter
                  <Icon name="send" size={16} />
                </>
              )}
            </button>
          </form>

          <div className="demo-box">
            <h3>Comptes de démonstration</h3>
            <div className="demo-buttons">
              {DEMO_ACCOUNTS.map((account) => (
                <button
                  key={account.email}
                  type="button"
                  className="demo-btn"
                  onClick={() => fillDemoAccount(account)}
                >
                  <strong>{account.label}</strong>
                  {account.email}
                </button>
              ))}
            </div>
            <p className="demo-hint">
              Cliquez pour préremplir le formulaire, puis validez.
            </p>
          </div>

          <p className="login-foot">
            Authentification connectée à l'API — démarrez le backend avant de vous
            connecter.
          </p>
        </div>
      </section>
    </div>
  )
}
