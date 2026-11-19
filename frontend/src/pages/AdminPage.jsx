import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { useAuth } from '../context/AuthContext'
import {
  createUser,
  deleteDocument,
  deleteUser,
  downloadDocumentFile,
  listDocuments,
  listUsers,
  replaceDocumentFile,
  updateDocument,
  updateUser,
  uploadDocument,
} from '../api/client'
import Icon from '../components/Icon'
import {
  DOCUMENT_STATUSES,
  FILIERES,
  STATUS_LABELS,
} from '../constants'
import { formatBytes, formatDateTime, initials } from '../utils/format'

const EMPTY_USER = { name: '', email: '', password: '', role: 'user' }
const EMPTY_DOCUMENT = {
  name: '',
  filiere: 'GI-ILSI',
  encadrant: '',
  author: '',
  year: new Date().getFullYear(),
  company: '',
  status: 'waiting',
  file: null,
  existingFileName: '',
}

export default function AdminPage() {
  const { user, token, logout } = useAuth()
  const navigate = useNavigate()

  const [tab, setTab] = useState('users')
  const [search, setSearch] = useState('')
  const [rows, setRows] = useState([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [version, setVersion] = useState(0)

  const [modal, setModal] = useState(null)
  const [form, setForm] = useState({})
  const [formError, setFormError] = useState('')
  const [saving, setSaving] = useState(false)

  useEffect(() => {
    let alive = true
    setLoading(true)
    const timer = setTimeout(() => {
      const request =
        tab === 'users' ? listUsers(token, search) : listDocuments(token, search)
      request
        .then((data) => {
          if (!alive) return
          setRows(data)
          setError('')
        })
        .catch((err) => {
          if (!alive) return
          if (err.status === 401) {
            logout()
            navigate('/login', { replace: true })
            return
          }
          setError(err.message || 'Le chargement a échoué.')
        })
        .finally(() => {
          if (alive) setLoading(false)
        })
    }, 200)

    return () => {
      alive = false
      clearTimeout(timer)
    }
  }, [tab, search, version, token])

  useEffect(() => {
    if (!modal) return undefined
    function onKeyDown(event) {
      if (event.key === 'Escape') setModal(null)
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [modal])

  function switchTab(nextTab) {
    if (nextTab === tab) return
    setTab(nextTab)
    setSearch('')
    setRows([])
    setError('')
  }

  function openCreate() {
    setForm(tab === 'users' ? { ...EMPTY_USER } : { ...EMPTY_DOCUMENT })
    setFormError('')
    setModal({ type: tab, mode: 'create' })
  }

  function openEdit(row) {
    if (tab === 'users') {
      setForm({
        name: row.name,
        email: row.email,
        password: '',
        role: row.role,
      })
    } else {
      setForm({
        name: row.name,
        filiere: row.filiere,
        encadrant: row.encadrant,
        author: row.author ?? '',
        year: row.year ?? new Date().getFullYear(),
        company: row.company ?? '',
        status: row.status ?? 'waiting',
        file: null,
        existingFileName: row.file_name ?? '',
      })
    }
    setFormError('')
    setModal({ type: tab, mode: 'edit', id: row.id })
  }

  function updateForm(field, value) {
    setForm((previous) => ({ ...previous, [field]: value }))
  }

  async function handleSave(event) {
    event.preventDefault()
    if (!modal) return
    setSaving(true)
    setFormError('')

    try {
      if (modal.type === 'users') {
        if (modal.mode === 'create') await createUser(token, form)
        else await updateUser(token, modal.id, form)
      } else {
        const metadata = {
          name: form.name,
          filiere: form.filiere,
          encadrant: form.encadrant,
          author: form.author,
          year: Number(form.year),
          company: form.company?.trim() || null,
          status: form.status,
        }
        if (modal.mode === 'create') {
          if (!form.file) {
            throw new Error('Le fichier PDF est obligatoire.')
          }
          await uploadDocument(token, { ...metadata, file: form.file })
        } else {
          await updateDocument(token, modal.id, metadata)
          if (form.file) {
            await replaceDocumentFile(token, modal.id, form.file)
          }
        }
      }
      setModal(null)
      setVersion((value) => value + 1)
    } catch (err) {
      if (err.status === 401) {
        logout()
        navigate('/login', { replace: true })
        return
      }
      setFormError(err.message || "L'enregistrement a échoué.")
    } finally {
      setSaving(false)
    }
  }

  async function handleDelete(row) {
    const label =
      tab === 'users' ? `${row.name} (${row.email})` : `« ${row.name} »`
    if (!window.confirm(`Supprimer ${label} ?`)) return

    try {
      if (tab === 'users') await deleteUser(token, row.id)
      else await deleteDocument(token, row.id)
      setVersion((value) => value + 1)
    } catch (err) {
      if (err.status === 401) {
        logout()
        navigate('/login', { replace: true })
        return
      }
      setError(err.message || 'La suppression a échoué.')
    }
  }

  async function handleDownload(row) {
    try {
      const blob = await downloadDocumentFile(token, row.id)
      const url = URL.createObjectURL(blob)
      const link = document.createElement('a')
      link.href = url
      link.download = row.file_name || `document-${row.id}.pdf`
      document.body.appendChild(link)
      link.click()
      link.remove()
      URL.revokeObjectURL(url)
    } catch (err) {
      if (err.status === 401) {
        logout()
        navigate('/login', { replace: true })
        return
      }
      setError(err.message || 'Le téléchargement a échoué.')
    }
  }

  return (
    <div className="admin-page">
      <header className="admin-header">
        <button type="button" className="back-btn" onClick={() => navigate('/chat')}>
          <Icon name="back" size={16} />
          Retour au chat
        </button>

        <div className="admin-heading">
          <h1>Administration</h1>
          <span>Gestion des utilisateurs et des mémoires</span>
        </div>

        <div className="admin-user-chip">
          <span className={`mini-avatar ${user.role}`}>{initials(user.name)}</span>
          <div>
            <strong>{user.name}</strong>
            <span>Administrateur</span>
          </div>
        </div>
      </header>

      <main className="admin-main">
        <div className="admin-toolbar">
          <div className="tabs">
            <button
              type="button"
              className={tab === 'users' ? 'active' : ''}
              onClick={() => switchTab('users')}
            >
              <Icon name="users" size={16} />
              Utilisateurs
            </button>
            <button
              type="button"
              className={tab === 'documents' ? 'active' : ''}
              onClick={() => switchTab('documents')}
            >
              <Icon name="file" size={16} />
              Documents
            </button>
          </div>

          <div className="toolbar-right">
            <div className="search-box">
              <Icon name="search" size={16} />
              <input
                value={search}
                onChange={(event) => setSearch(event.target.value)}
                placeholder={
                  tab === 'users'
                    ? 'Rechercher un nom ou un email…'
                    : 'Rechercher un document, un auteur…'
                }
                aria-label="Rechercher"
              />
            </div>
            <button type="button" className="primary" onClick={openCreate}>
              <Icon name="plus" size={16} />
              Ajouter
            </button>
          </div>
        </div>

        {error && (
          <div className="banner error admin-banner" role="alert">
            <span>{error}</span>
            <button
              type="button"
              onClick={() => setError('')}
              aria-label="Fermer le message d'erreur"
            >
              <Icon name="close" size={14} />
            </button>
          </div>
        )}

        <div className="panel">
          {loading ? (
            <div className="center-state table-loading">
              <span className="spinner" />
              Chargement…
            </div>
          ) : rows.length === 0 ? (
            <div className="table-empty">
              {search
                ? 'Aucun résultat pour cette recherche.'
                : tab === 'users'
                  ? 'Aucun utilisateur pour le moment.'
                  : 'Aucun document pour le moment.'}
            </div>
          ) : (
            <table className="data-table">
              <thead>
                {tab === 'users' ? (
                  <tr>
                    <th>Utilisateur</th>
                    <th>Rôle</th>
                    <th>Créé le</th>
                    <th aria-label="Actions" />
                  </tr>
                ) : (
                  <tr>
                    <th>Document</th>
                    <th>Auteur</th>
                    <th>Filière</th>
                    <th>Encadrant</th>
                    <th>Année</th>
                    <th>Statut</th>
                    <th aria-label="Actions" />
                  </tr>
                )}
              </thead>
              <tbody>
                {rows.map((row) =>
                  tab === 'users' ? (
                    <tr key={row.id}>
                      <td>
                        <div className="cell-user">
                          <span className={`mini-avatar ${row.role}`}>
                            {initials(row.name)}
                          </span>
                          <div className="cell-text">
                            <strong>{row.name}</strong>
                            <span>{row.email}</span>
                          </div>
                        </div>
                      </td>
                      <td>
                        <span className={`role-badge ${row.role}`}>
                          {row.role === 'admin' ? 'Administrateur' : 'Utilisateur'}
                        </span>
                      </td>
                      <td className="muted">{formatDateTime(row.created_at)}</td>
                      <td className="actions">
                        <button
                          type="button"
                          className="icon-btn"
                          title="Modifier"
                          aria-label={`Modifier ${row.name}`}
                          onClick={() => openEdit(row)}
                        >
                          <Icon name="pencil" size={15} />
                        </button>
                        <button
                          type="button"
                          className="icon-btn danger"
                          title={
                            row.id === user.id
                              ? 'Vous ne pouvez pas supprimer votre propre compte'
                              : 'Supprimer'
                          }
                          aria-label={`Supprimer ${row.name}`}
                          disabled={row.id === user.id}
                          onClick={() => handleDelete(row)}
                        >
                          <Icon name="trash" size={15} />
                        </button>
                      </td>
                    </tr>
                  ) : (
                    <tr key={row.id}>
                      <td>
                        <div className="cell-doc">
                          <span className="doc-icon">
                            <Icon name="file" size={15} />
                          </span>
                          <div className="cell-text">
                            <strong title={row.name}>{row.name}</strong>
                            <span
                              title={
                                [row.file_name, row.file_path]
                                  .filter(Boolean)
                                  .join(' — ') || undefined
                              }
                            >
                              {row.file_name
                                ? row.file_size
                                  ? `PDF · ${formatBytes(row.file_size)}`
                                  : 'PDF stocké'
                                : 'Métadonnées seules'}
                            </span>
                          </div>
                        </div>
                      </td>
                      <td>
                        <div className="cell-text">
                          <strong>{row.author}</strong>
                          {row.company && <span>{row.company}</span>}
                        </div>
                      </td>
                      <td className="muted">{row.filiere}</td>
                      <td className="muted">{row.encadrant}</td>
                      <td className="muted">{row.year}</td>
                      <td>
                        <span className={`status-badge ${row.status}`}>
                          {STATUS_LABELS[row.status] ?? row.status}
                        </span>
                      </td>
                      <td className="actions">
                        {row.file_name && (
                          <button
                            type="button"
                            className="icon-btn"
                            title="Télécharger le PDF"
                            aria-label={`Télécharger ${row.name}`}
                            onClick={() => handleDownload(row)}
                          >
                            <Icon name="download" size={15} />
                          </button>
                        )}
                        <button
                          type="button"
                          className="icon-btn"
                          title="Modifier"
                          aria-label={`Modifier ${row.name}`}
                          onClick={() => openEdit(row)}
                        >
                          <Icon name="pencil" size={15} />
                        </button>
                        <button
                          type="button"
                          className="icon-btn danger"
                          title="Supprimer"
                          aria-label={`Supprimer ${row.name}`}
                          onClick={() => handleDelete(row)}
                        >
                          <Icon name="trash" size={15} />
                        </button>
                      </td>
                    </tr>
                  ),
                )}
              </tbody>
            </table>
          )}
        </div>
      </main>

      {modal && (
        <div
          className="modal-overlay"
          onMouseDown={(event) => {
            if (event.target === event.currentTarget) setModal(null)
          }}
        >
          <div className="modal-card" role="dialog" aria-modal="true">
            <div className="modal-head">
              <h2>
                {modal.mode === 'create' ? 'Ajouter' : 'Modifier'}{' '}
                {modal.type === 'users' ? 'un utilisateur' : 'un document'}
              </h2>
              <button
                type="button"
                className="icon-btn"
                aria-label="Fermer"
                onClick={() => setModal(null)}
              >
                <Icon name="close" size={16} />
              </button>
            </div>

            <form onSubmit={handleSave}>
              {modal.type === 'users' ? (
                <>
                  <label>
                    Nom complet
                    <input
                      autoFocus
                      value={form.name ?? ''}
                      onChange={(event) => updateForm('name', event.target.value)}
                      required
                    />
                  </label>
                  <label>
                    Adresse email
                    <input
                      type="email"
                      value={form.email ?? ''}
                      onChange={(event) => updateForm('email', event.target.value)}
                      required
                    />
                  </label>
                  <label>
                    Mot de passe
                    <input
                      type="password"
                      value={form.password ?? ''}
                      onChange={(event) =>
                        updateForm('password', event.target.value)
                      }
                      required={modal.mode === 'create'}
                      placeholder={
                        modal.mode === 'edit'
                          ? 'Laisser vide pour conserver le mot de passe'
                          : ''
                      }
                    />
                  </label>
                  <label>
                    Rôle
                    <select
                      value={form.role ?? 'user'}
                      onChange={(event) => updateForm('role', event.target.value)}
                    >
                      <option value="user">Utilisateur</option>
                      <option value="admin">Administrateur</option>
                    </select>
                  </label>
                </>
              ) : (
                <>
                  <label>
                    Nom du document
                    <input
                      autoFocus
                      value={form.name ?? ''}
                      onChange={(event) => updateForm('name', event.target.value)}
                      required
                    />
                  </label>
                  <label>
                    Auteur
                    <input
                      value={form.author ?? ''}
                      onChange={(event) => updateForm('author', event.target.value)}
                      required
                    />
                  </label>
                  <label>
                    Entreprise (optionnel)
                    <input
                      value={form.company ?? ''}
                      onChange={(event) => updateForm('company', event.target.value)}
                    />
                  </label>
                  <label>
                    Filière
                    <select
                      id="document-filiere"
                      value={form.filiere ?? 'GI-ILSI'}
                      onChange={(event) =>
                        updateForm('filiere', event.target.value)
                      }
                      required
                    >
                      {FILIERES.map((filiere) => (
                        <option key={filiere} value={filiere}>
                          {filiere}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label>
                    Encadrant
                    <input
                      value={form.encadrant ?? ''}
                      onChange={(event) =>
                        updateForm('encadrant', event.target.value)
                      }
                      required
                    />
                  </label>
                  <label>
                    Année
                    <input
                      type="number"
                      min="1900"
                      max="2100"
                      value={form.year ?? ''}
                      onChange={(event) => updateForm('year', event.target.value)}
                      required
                    />
                  </label>
                  <label>
                    Statut
                    <select
                      id="document-status"
                      value={form.status ?? 'waiting'}
                      onChange={(event) => updateForm('status', event.target.value)}
                    >
                      {DOCUMENT_STATUSES.map((status) => (
                        <option key={status} value={status}>
                          {STATUS_LABELS[status]}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label>
                    Fichier PDF{' '}
                    {modal.mode === 'create' ? '(obligatoire)' : '(remplacer)'}
                    <input
                      id="document-file"
                      type="file"
                      accept="application/pdf,.pdf"
                      required={modal.mode === 'create'}
                      onChange={(event) =>
                        updateForm('file', event.target.files?.[0] ?? null)
                      }
                    />
                  </label>
                  <p className="file-hint">
                    {form.file
                      ? `Sélectionné : ${form.file.name} (${formatBytes(form.file.size)})`
                      : form.existingFileName
                        ? `Fichier actuel : ${form.existingFileName}`
                        : 'Aucun fichier sélectionné.'}
                  </p>
                  <p className="form-note">
                    <Icon name="file" size={14} />
                    <span>PDF · 50 Mo maximum · stocké dans le dossier <code>pdf/</code>.</span>
                  </p>
                </>
              )}

              {formError && <div className="form-error">{formError}</div>}

              <div className="modal-actions">
                <button
                  type="button"
                  className="ghost"
                  onClick={() => setModal(null)}
                >
                  Annuler
                </button>
                <button type="submit" className="primary" disabled={saving}>
                  {saving ? (
                    <>
                      <span className="spinner" />
                      Enregistrement…
                    </>
                  ) : (
                    'Enregistrer'
                  )}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  )
}
