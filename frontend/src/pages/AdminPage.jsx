import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { useAuth } from '../context/AuthContext'
import {
  createUser,
  deleteIngestedDocument,
  deleteUser,
  downloadDocumentFile,
  getIngestionStatus,
  listDocuments,
  listUsers,
  reindexDocument,
  replaceDocumentFile,
  syncDocumentMetadata,
  updateDocument,
  updateUser,
  uploadDocument,
  uploadDocumentsBulk,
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
  metadataMode: 'auto',
  files: [],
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
  const [processing, setProcessing] = useState(() => new Set())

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
    setForm(
      tab === 'users'
        ? { ...EMPTY_USER }
        : { ...EMPTY_DOCUMENT, files: [] },
    )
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
        metadataMode: row.metadata_mode ?? 'auto',
        files: [],
        existingFileName: row.file_name ?? '',
      })
    }
    setFormError('')
    setModal({ type: tab, mode: 'edit', id: row.id })
  }

  function updateForm(field, value) {
    setForm((previous) => ({ ...previous, [field]: value }))
  }

  function handleFilesChange(fileList) {
    const files = Array.from(fileList ?? [])
    setForm((previous) => ({
      ...previous,
      files,
      // Selecting several files at once forces automatic metadata filling.
      metadataMode: files.length > 1 ? 'auto' : previous.metadataMode,
    }))
  }

  function markProcessing(documentId, active) {
    setProcessing((previous) => {
      const next = new Set(previous)
      if (active) next.add(documentId)
      else next.delete(documentId)
      return next
    })
  }

  function handleUnauthorized(err) {
    if (err?.status !== 401) return false
    logout()
    navigate('/login', { replace: true })
    return true
  }

  async function followIngestion(documentId) {
    markProcessing(documentId, true)
    for (let attempt = 0; attempt < 160; attempt += 1) {
      await new Promise((resolve) => setTimeout(resolve, 1500))
      let status
      try {
        status = await getIngestionStatus(token, documentId)
      } catch (err) {
        markProcessing(documentId, false)
        if (!handleUnauthorized(err)) {
          setError(err.message || "Impossible de suivre l'indexation.")
        }
        return
      }

      setRows((previous) =>
        previous.map((row) =>
          row.id === documentId
            ? {
                ...row,
                name: status.name ?? row.name,
                status: status.status,
                status_detail: status.status_detail,
              }
            : row,
        ),
      )

      if (status.status === 'indexed' || status.status === 'error') {
        markProcessing(documentId, false)
        if (status.status === 'error') {
          setError(
            `Document #${documentId} : ${
              status.status_detail?.error || 'indexation échouée.'
            }`,
          )
          return
        }
        setVersion((value) => value + 1)
        return
      }
    }

    markProcessing(documentId, false)
    setError(
      `L'indexation du document #${documentId} est toujours en cours. Rechargez la page pour voir son statut.`,
    )
  }

  async function startIngestion(documentId) {
    setError('')
    await reindexDocument(token, documentId)
    setRows((previous) =>
      previous.map((row) =>
        row.id === documentId ? { ...row, status: 'waiting' } : row,
      ),
    )
    followIngestion(documentId)
  }

  async function handleIngest(row) {
    if (processing.has(row.id)) return
    try {
      await startIngestion(row.id)
    } catch (err) {
      if (!handleUnauthorized(err)) {
        setError(err.message || "L'indexation n'a pas pu démarrer.")
      }
    }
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
        setModal(null)
        setVersion((value) => value + 1)
        return
      }

      const files = form.files ?? []
      const metadataMode = form.metadataMode ?? 'auto'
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
        if (files.length === 0) {
          throw new Error('Le fichier PDF est obligatoire.')
        }

        // Several files at once: automatic metadata only, no manual form.
        if (files.length > 1) {
          const result = await uploadDocumentsBulk(token, files)
          const ids = result?.ids ?? []
          const rejected = result?.rejected ?? []
          setModal(null)
          setVersion((value) => value + 1)

          if (rejected.length) {
            setError(
              `${rejected.length} fichier(s) ignoré(s) : ` +
                rejected
                  .map((item) => `${item.filename} (${item.detail})`)
                  .join(' · '),
            )
          }

          for (const id of ids) {
            try {
              await startIngestion(id)
            } catch (err) {
              if (handleUnauthorized(err)) return
              setError(
                `Documents ajoutés, mais l'indexation de #${id} n'a pas pu démarrer : ${
                  err.message || err
                }`,
              )
            }
          }
          return
        }

        const created = await uploadDocument(token, {
          file: files[0],
          metadataMode,
          ...metadata,
        })
        setModal(null)
        setVersion((value) => value + 1)
        try {
          await startIngestion(created.id)
        } catch (err) {
          if (handleUnauthorized(err)) return
          setError(
            `Document créé, mais l'indexation n'a pas pu démarrer : ${
              err.message || err
            }`,
          )
        }
        return
      }

      await updateDocument(token, modal.id, {
        ...metadata,
        metadata_mode: metadataMode,
      })
      const current = rows.find((row) => row.id === modal.id)

      if (files.length) {
        await replaceDocumentFile(token, modal.id, files[0])
        setModal(null)
        setVersion((value) => value + 1)
        try {
          await startIngestion(modal.id)
        } catch (err) {
          if (handleUnauthorized(err)) return
          setError(
            `Document mis à jour, mais la réindexation n'a pas pu démarrer : ${
              err.message || err
            }`,
          )
        }
        return
      }

      if (current?.status === 'indexed') {
        const syncFields = {
          name: metadata.name,
          filiere: metadata.filiere,
          encadrant: metadata.encadrant,
          author: metadata.author,
          year: metadata.year,
          company: metadata.company,
        }
        try {
          await syncDocumentMetadata(token, modal.id, syncFields)
        } catch (err) {
          if (!handleUnauthorized(err)) {
            setError(
              `Métadonnées mises à jour, mais la synchronisation de l'index a échoué : ${
                err.message || err
              }`,
            )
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
    if (tab === 'documents' && processing.has(row.id)) return
    const label =
      tab === 'users' ? `${row.name} (${row.email})` : `« ${row.name} »`
    if (!window.confirm(`Supprimer ${label} ?`)) return

    try {
      if (tab === 'users') await deleteUser(token, row.id)
      else await deleteIngestedDocument(token, row.id)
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

  const documentModal = modal?.type === 'documents'
  const documentCreating = documentModal && modal.mode === 'create'
  const selectedFiles = form.files ?? []
  const bulkAdd = documentCreating && selectedFiles.length > 1
  const metadataMode = form.metadataMode ?? 'auto'
  // Edit always shows the current metadata; create shows it only in manual mode.
  const showMetadataFields =
    documentModal && (!documentCreating || metadataMode === 'manual')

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
            <table
              className={`data-table ${
                tab === 'documents' ? 'documents-table' : ''
              }`}
            >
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
                            <span
                              className={`mode-badge ${
                                row.metadata_mode === 'manual'
                                  ? 'manual'
                                  : 'auto'
                              }`}
                            >
                              {row.metadata_mode === 'manual'
                                ? 'Remplissage manuel'
                                : 'Remplissage auto (IA)'}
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
                        <div className="status-cell">
                          <span
                            className={`status-badge ${row.status}`}
                            title={
                              row.status_detail?.error || undefined
                            }
                          >
                            {STATUS_LABELS[row.status] ?? row.status}
                          </span>
                          {processing.has(row.id) && (
                            <span
                              className="mini-spinner"
                              title="Indexation en cours"
                              aria-label="Indexation en cours"
                            />
                          )}
                        </div>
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
                        {row.file_name && (
                          <button
                            type="button"
                            className="icon-btn"
                            title={
                              processing.has(row.id)
                                ? 'Indexation en cours'
                                : 'Indexer / réindexer'
                            }
                            aria-label={`Indexer ${row.name}`}
                            disabled={processing.has(row.id)}
                            onClick={() => handleIngest(row)}
                          >
                            <Icon name="refresh" size={15} />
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
                          title={
                            processing.has(row.id)
                              ? 'Indexation en cours'
                              : 'Supprimer'
                          }
                          aria-label={`Supprimer ${row.name}`}
                          disabled={processing.has(row.id)}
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
                  {documentCreating && (
                    <>
                      <label>
                        Fichiers PDF (un ou plusieurs)
                        <input
                          autoFocus
                          id="document-files"
                          type="file"
                          accept="application/pdf,.pdf"
                          multiple
                          required
                          onChange={(event) =>
                            handleFilesChange(event.target.files)
                          }
                        />
                      </label>
                      <p className="file-hint">
                        {selectedFiles.length === 0
                          ? 'Aucun fichier sélectionné.'
                          : selectedFiles.length === 1
                            ? `Sélectionné : ${selectedFiles[0].name} (${formatBytes(
                                selectedFiles[0].size,
                              )})`
                            : `${selectedFiles.length} fichiers sélectionnés.`}
                      </p>
                    </>
                  )}

                  <div className="mode-choice">
                    <span className="mode-choice-label">
                      Remplissage des métadonnées
                    </span>
                    <div className="mode-options">
                      <button
                        type="button"
                        className={metadataMode === 'auto' ? 'active' : ''}
                        onClick={() => updateForm('metadataMode', 'auto')}
                      >
                        Automatique (IA)
                      </button>
                      <button
                        type="button"
                        className={metadataMode === 'manual' ? 'active' : ''}
                        disabled={bulkAdd}
                        title={
                          bulkAdd
                            ? "L'ajout multiple utilise le remplissage automatique"
                            : undefined
                        }
                        onClick={() => updateForm('metadataMode', 'manual')}
                      >
                        Manuel
                      </button>
                    </div>
                    <p className="file-hint">
                      {bulkAdd
                        ? 'Plusieurs fichiers sélectionnés : le remplissage sera automatique pour tous.'
                        : metadataMode === 'manual'
                          ? "Les informations saisies ne seront jamais écrasées par l'IA."
                          : 'Les informations seront extraites du PDF par IA.'}
                    </p>
                  </div>

                  {showMetadataFields && (
                    <>
                      <label>
                        Nom du document
                        <input
                          autoFocus={!documentCreating}
                          className="title-input"
                          value={form.name ?? ''}
                          onChange={(event) =>
                            updateForm('name', event.target.value)
                          }
                          required
                        />
                      </label>
                      <label>
                        Auteur
                        <input
                          className="author-input"
                          value={form.author ?? ''}
                          onChange={(event) =>
                            updateForm('author', event.target.value)
                          }
                          required
                        />
                      </label>
                      <label>
                        Entreprise (optionnel)
                        <input
                          value={form.company ?? ''}
                          onChange={(event) =>
                            updateForm('company', event.target.value)
                          }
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
                          onChange={(event) =>
                            updateForm('year', event.target.value)
                          }
                          required
                        />
                      </label>
                      {!documentCreating && (
                        <label>
                          Statut
                          <select
                            id="document-status"
                            value={form.status ?? 'waiting'}
                            onChange={(event) =>
                              updateForm('status', event.target.value)
                            }
                          >
                            {DOCUMENT_STATUSES.map((status) => (
                              <option key={status} value={status}>
                                {STATUS_LABELS[status]}
                              </option>
                            ))}
                          </select>
                        </label>
                      )}
                    </>
                  )}

                  {!documentCreating && (
                    <>
                      <label>
                        Remplacer le fichier PDF (optionnel)
                        <input
                          id="document-file"
                          type="file"
                          accept="application/pdf,.pdf"
                          onChange={(event) =>
                            handleFilesChange(event.target.files)
                          }
                        />
                      </label>
                      <p className="file-hint">
                        {selectedFiles.length
                          ? `Sélectionné : ${selectedFiles[0].name} (${formatBytes(
                              selectedFiles[0].size,
                            )})`
                          : form.existingFileName
                            ? `Fichier actuel : ${form.existingFileName}`
                            : 'Aucun fichier sélectionné.'}
                      </p>
                    </>
                  )}

                  <p className="form-note">
                    <Icon name="file" size={14} />
                    <span>
                      PDF · 50 Mo maximum · stocké dans le dossier{' '}
                      <code>pdf/</code> · l'indexation démarre automatiquement.
                    </span>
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
                  ) : modal.type === 'documents' && modal.mode === 'create' ? (
                    bulkAdd
                      ? `Enregistrer et indexer ${selectedFiles.length} documents`
                      : 'Enregistrer et indexer'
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
