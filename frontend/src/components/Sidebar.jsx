import { useState } from 'react'
import Icon from './Icon'
import { formatRelative, initials } from '../utils/format'

export default function Sidebar({
  histories,
  selectedId,
  onSelect,
  onCreate,
  onRename,
  onDelete,
  user,
  onLogout,
  open,
  onClose,
}) {
  const [editingId, setEditingId] = useState(null)
  const [editingValue, setEditingValue] = useState('')

  function beginRename(history) {
    setEditingId(history.id)
    setEditingValue(history.titre)
  }

  async function commitRename() {
    const titre = editingValue.trim()
    if (titre && editingId) await onRename(editingId, titre)
    setEditingId(null)
    setEditingValue('')
  }

  function cancelRename() {
    setEditingId(null)
    setEditingValue('')
  }

  return (
    <aside className={`sidebar ${open ? 'open' : ''}`}>
      <div className="sidebar-brand">
        <div className="brand-mark">
          <Icon name="spark" size={18} />
        </div>
        <div>
          <strong>RAG Université</strong>
          <span>Mémoires & articles</span>
        </div>
        <button
          type="button"
          className="icon-btn sidebar-close"
          onClick={onClose}
          aria-label="Fermer le menu"
        >
          <Icon name="close" size={16} />
        </button>
      </div>

      <button type="button" className="new-chat-btn" onClick={onCreate}>
        <Icon name="plus" size={16} />
        Nouvelle discussion
      </button>

      <div className="sidebar-label">Historiques</div>

      <nav className="history-list">
        {histories.length === 0 && (
          <p className="sidebar-empty">
            Aucune discussion pour le moment. Posez votre première question pour en
            créer une.
          </p>
        )}

        {histories.map((history) => (
          <div
            key={history.id}
            className={`history-item ${history.id === selectedId ? 'active' : ''}`}
          >
            {editingId === history.id ? (
              <form
                className="rename-form"
                onSubmit={(event) => {
                  event.preventDefault()
                  commitRename()
                }}
                onBlur={(event) => {
                  if (!event.currentTarget.contains(event.relatedTarget)) {
                    cancelRename()
                  }
                }}
              >
                <input
                  autoFocus
                  value={editingValue}
                  onChange={(event) => setEditingValue(event.target.value)}
                  onKeyDown={(event) => {
                    if (event.key === 'Escape') cancelRename()
                  }}
                  aria-label="Nouveau nom de la discussion"
                />
                <button
                  type="submit"
                  className="icon-btn"
                  title="Valider"
                  aria-label="Valider le nouveau nom"
                >
                  <Icon name="check" size={14} />
                </button>
              </form>
            ) : (
              <>
                <button
                  type="button"
                  className="history-main"
                  onClick={() => onSelect(history.id)}
                  title={history.titre}
                >
                  <span className="history-title">{history.titre}</span>
                  <span className="history-date">
                    {formatRelative(history.creation_date)}
                  </span>
                </button>
                <div className="history-actions">
                  <button
                    type="button"
                    className="icon-btn"
                    title="Renommer"
                    onClick={() => beginRename(history)}
                  >
                    <Icon name="pencil" size={14} />
                  </button>
                  <button
                    type="button"
                    className="icon-btn danger"
                    title="Supprimer"
                    onClick={() => {
                      if (window.confirm(`Supprimer « ${history.titre} » ?`)) {
                        onDelete(history.id)
                      }
                    }}
                  >
                    <Icon name="trash" size={14} />
                  </button>
                </div>
              </>
            )}
          </div>
        ))}
      </nav>

      <div className="sidebar-footer">
        <div className="user-avatar">{initials(user.name)}</div>
        <div className="user-info">
          <span className="user-name">{user.name}</span>
          <span className={`role-badge ${user.role}`}>
            {user.role === 'admin' ? 'Administrateur' : 'Utilisateur'}
          </span>
        </div>
        <button
          type="button"
          className="icon-btn"
          title="Se déconnecter"
          aria-label="Se déconnecter"
          onClick={onLogout}
        >
          <Icon name="logout" size={16} />
        </button>
      </div>
    </aside>
  )
}
