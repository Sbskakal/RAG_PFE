import { useEffect, useRef, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { useAuth } from '../context/AuthContext'
import {
  deleteHistory,
  deleteMessage,
  getHistories,
  getMessages,
  renameHistory,
  sendMessage,
  updateMessage,
} from '../mock/api'
import Sidebar from '../components/Sidebar'
import Icon from '../components/Icon'
import { formatRelative, formatTime, initials } from '../utils/format'

const SUGGESTIONS = [
  "Qu'est-ce que le RAG et comment est-il utilisé pour la recherche académique ?",
  'Comment fonctionne la reconnaissance de texte manuscrit arabe ?',
  'Quelles sont les principales menaces sur les réseaux IoT ?',
  'Comment le reinforcement learning optimise-t-il les chaînes logistiques ?',
]

function Welcome({ onAsk }) {
  return (
    <div className="welcome">
      <div className="welcome-orb">
        <Icon name="spark" size={28} />
      </div>
      <h2>Explorez les mémoires de l'université</h2>
      <p>
        Posez une question : l'assistant retrouve les passages pertinents dans les
        mémoires et articles, puis répond avec ses sources.
      </p>
      <div className="suggestions">
        {SUGGESTIONS.map((suggestion) => (
          <button key={suggestion} type="button" onClick={() => onAsk(suggestion)}>
            {suggestion}
          </button>
        ))}
      </div>
    </div>
  )
}

export default function ChatPage() {
  const { user, logout } = useAuth()
  const navigate = useNavigate()
  const params = useParams()

  const selectedId = params.historyId ? Number(params.historyId) : null

  const [histories, setHistories] = useState([])
  const [historiesLoaded, setHistoriesLoaded] = useState(false)
  const [messages, setMessages] = useState([])
  const [loadingMessages, setLoadingMessages] = useState(false)
  const [input, setInput] = useState('')
  const [sending, setSending] = useState(false)
  const [error, setError] = useState('')
  const [sidebarOpen, setSidebarOpen] = useState(false)
  const [editingId, setEditingId] = useState(null)
  const [editingText, setEditingText] = useState('')

  const textareaRef = useRef(null)
  const bottomRef = useRef(null)

  const isAdmin = user.role === 'admin'
  const selectedHistory = histories.find((history) => history.id === selectedId)

  // Load the sidebar histories once per user.
  useEffect(() => {
    let alive = true
    getHistories(user.id).then((list) => {
      if (!alive) return
      setHistories(list)
      setHistoriesLoaded(true)
    })
    return () => {
      alive = false
    }
  }, [user.id])

  // Load the selected conversation.
  useEffect(() => {
    setEditingId(null)
    setEditingText('')
    setError('')

    if (!selectedId) {
      setMessages([])
      setLoadingMessages(false)
      return undefined
    }

    let alive = true
    setLoadingMessages(true)
    getMessages(selectedId)
      .then((list) => {
        if (alive) setMessages(list)
      })
      .catch((err) => {
        if (alive) setError(err.message || 'Impossible de charger la discussion.')
      })
      .finally(() => {
        if (alive) setLoadingMessages(false)
      })

    return () => {
      alive = false
    }
  }, [selectedId])

  // A history id that does not belong to the user must not stay in the URL.
  useEffect(() => {
    if (!historiesLoaded || !selectedId) return
    if (!histories.some((history) => history.id === selectedId)) {
      navigate('/chat', { replace: true })
    }
  }, [historiesLoaded, selectedId, histories, navigate])

  // Keep the conversation scrolled to the latest message.
  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' })
  }, [messages, sending])

  function autoResize(element) {
    element.style.height = 'auto'
    element.style.height = `${Math.min(element.scrollHeight, 160)}px`
  }

  function resetTextarea() {
    if (textareaRef.current) textareaRef.current.style.height = 'auto'
  }

  async function handleSend(explicitText) {
    const text = (explicitText ?? input).trim()
    if (!text || sending) return

    setInput('')
    resetTextarea()
    setError('')
    setSending(true)

    const optimistic = {
      id: `tmp-${Date.now()}`,
      id_history: selectedId,
      date_creation: new Date().toISOString(),
      message: text,
      sender: 'human',
      citation: null,
    }
    setMessages((previous) => [...previous, optimistic])

    try {
      const result = await sendMessage({ historyId: selectedId, text, user })
      const freshHistories = await getHistories(user.id)
      setHistories(freshHistories)

      if (!selectedId) {
        navigate(`/chat/${result.historyId}`, { replace: true })
        setMessages([result.userMessage, result.answer])
      } else {
        setMessages((previous) => [
          ...previous.filter((message) => message.id !== optimistic.id),
          result.userMessage,
          result.answer,
        ])
      }
    } catch (err) {
      setMessages((previous) =>
        previous.filter((message) => message.id !== optimistic.id),
      )
      setError(err.message || "L'envoi du message a échoué.")
    } finally {
      setSending(false)
    }
  }

  function handleKeyDown(event) {
    if (event.nativeEvent.isComposing) return
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault()
      handleSend()
    }
  }

  function handleSelectHistory(historyId) {
    setSidebarOpen(false)
    navigate(`/chat/${historyId}`)
  }

  function handleNewChat() {
    setSidebarOpen(false)
    navigate('/chat')
  }

  async function handleRenameHistory(historyId, titre) {
    try {
      const updated = await renameHistory(historyId, titre)
      setHistories((previous) =>
        previous.map((history) => (history.id === historyId ? updated : history)),
      )
    } catch (err) {
      setError(err.message || 'Le renommage a échoué.')
    }
  }

  async function handleDeleteHistory(historyId) {
    try {
      await deleteHistory(historyId)
      setHistories((previous) =>
        previous.filter((history) => history.id !== historyId),
      )
      if (historyId === selectedId) navigate('/chat')
    } catch (err) {
      setError(err.message || 'La suppression a échoué.')
    }
  }

  function startEditing(message) {
    setEditingId(message.id)
    setEditingText(message.message)
  }

  function cancelEditing() {
    setEditingId(null)
    setEditingText('')
  }

  async function saveEdit() {
    const text = editingText.trim()
    if (!text || !editingId || !selectedId) return
    try {
      await updateMessage({ messageId: editingId, message: text, userId: user.id })
      setEditingId(null)
      setEditingText('')
      const refreshed = await getMessages(selectedId)
      setMessages(refreshed)
    } catch (err) {
      setError(err.message || 'La modification a échoué.')
    }
  }

  async function handleDeleteMessage(messageId) {
    if (!selectedId) return
    if (!window.confirm('Supprimer ce message et les messages suivants ?')) return
    try {
      await deleteMessage({ messageId, userId: user.id })
      const refreshed = await getMessages(selectedId)
      setMessages(refreshed)
    } catch (err) {
      setError(err.message || 'La suppression a échoué.')
    }
  }

  function renderMessage(message) {
    const isHuman = message.sender === 'human'
    const isEditing = editingId === message.id

    return (
      <div
        key={message.id}
        className={`message-row ${isHuman ? 'human' : 'ai'}`}
      >
        {!isHuman && (
          <div className="ai-avatar">
            <Icon name="spark" size={16} />
          </div>
        )}

        <div className="message-content">
          <div className="message-bubble">
            {isEditing ? (
              <div className="message-editor">
                <textarea
                  autoFocus
                  rows={3}
                  value={editingText}
                  onChange={(event) => setEditingText(event.target.value)}
                />
                <div className="editor-hint">
                  Modifier ce message supprime tous les messages suivants.
                </div>
                <div className="editor-actions">
                  <button type="button" className="ghost sm" onClick={cancelEditing}>
                    Annuler
                  </button>
                  <button type="button" className="primary sm" onClick={saveEdit}>
                    Enregistrer
                  </button>
                </div>
              </div>
            ) : (
              <p>{message.message}</p>
            )}
          </div>

          {!isHuman && message.citation && (
            <div className="citation-card">
              <div className="citation-icon">
                <Icon name="book" size={16} />
              </div>
              <div className="citation-body">
                <span className="citation-label">Source</span>
                <span className="citation-title">{message.citation.document1}</span>
                <span className="citation-meta">
                  {[
                    message.citation.filiere,
                    message.citation.encadrant,
                    message.citation.page ? `p. ${message.citation.page}` : null,
                  ]
                    .filter(Boolean)
                    .join(' · ')}
                </span>
              </div>
            </div>
          )}

          <div className="message-meta">
            <span>{formatTime(message.date_creation)}</span>
            {isHuman && !isEditing && (
              <span className="message-actions">
                <button
                  type="button"
                  title="Modifier"
                  aria-label="Modifier le message"
                  onClick={() => startEditing(message)}
                >
                  <Icon name="pencil" size={14} />
                </button>
                <button
                  type="button"
                  title="Supprimer"
                  aria-label="Supprimer le message"
                  onClick={() => handleDeleteMessage(message.id)}
                >
                  <Icon name="trash" size={14} />
                </button>
              </span>
            )}
          </div>
        </div>

        {isHuman && <div className="human-avatar">{initials(user.name)}</div>}
      </div>
    )
  }

  return (
    <div className="app-shell">
      <Sidebar
        histories={histories}
        selectedId={selectedId}
        onSelect={handleSelectHistory}
        onCreate={handleNewChat}
        onRename={handleRenameHistory}
        onDelete={handleDeleteHistory}
        user={user}
        onLogout={logout}
        open={sidebarOpen}
        onClose={() => setSidebarOpen(false)}
      />

      {sidebarOpen && (
        <div
          className="sidebar-scrim"
          onClick={() => setSidebarOpen(false)}
          aria-hidden="true"
        />
      )}

      <main className="chat-main">
        <header className="topbar">
          <div className="topbar-left">
            <button
              type="button"
              className="icon-btn menu-btn"
              aria-label="Ouvrir les discussions"
              onClick={() => setSidebarOpen(true)}
            >
              <Icon name="menu" size={18} />
            </button>
            <div>
              <h1>{selectedHistory ? selectedHistory.titre : 'Nouvelle discussion'}</h1>
              <span className="topbar-sub">
                {selectedHistory
                  ? `Historique · ${formatRelative(selectedHistory.creation_date)}`
                  : 'Posez votre première question'}
              </span>
            </div>
          </div>

          <button
            type="button"
            className={`admin-btn ${isAdmin ? '' : 'blocked'}`}
            onClick={isAdmin ? () => navigate('/admin') : undefined}
            aria-disabled={!isAdmin}
            title={
              isAdmin
                ? 'Ouvrir le panneau d’administration'
                : 'Accès réservé aux administrateurs'
            }
          >
            <Icon name="settings" size={16} />
            <span>Paramètres</span>
            {!isAdmin && <Icon name="lock" size={13} />}
          </button>
        </header>

        {error && (
          <div className="banner error" role="alert">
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

        <div className="messages-scroll">
          {loadingMessages ? (
            <div className="center-state">
              <span className="spinner" />
              Chargement de la discussion…
            </div>
          ) : messages.length === 0 ? (
            <Welcome onAsk={handleSend} />
          ) : (
            <div className="messages">
              {messages.map(renderMessage)}

              {sending && (
                <div className="message-row ai">
                  <div className="ai-avatar">
                    <Icon name="spark" size={16} />
                  </div>
                  <div className="message-content">
                    <div className="message-bubble typing" aria-label="L'assistant rédige">
                      <span />
                      <span />
                      <span />
                    </div>
                  </div>
                </div>
              )}
            </div>
          )}
          <div ref={bottomRef} />
        </div>

        <div className="chatbar-wrap">
          <div className="chatbar">
            <textarea
              ref={textareaRef}
              rows={1}
              value={input}
              placeholder={
                selectedHistory
                  ? 'Posez une question sur cette discussion…'
                  : "Posez une question sur les mémoires de l'université…"
              }
              onChange={(event) => {
                setInput(event.target.value)
                autoResize(event.target)
              }}
              onKeyDown={handleKeyDown}
            />
            <button
              type="button"
              className="send-btn"
              aria-label="Envoyer le message"
              onClick={() => handleSend()}
              disabled={!input.trim() || sending}
            >
              {sending ? <span className="spinner" /> : <Icon name="send" size={18} />}
            </button>
          </div>
          <p className="chatbar-hint">
            Entrée pour envoyer · Maj + Entrée pour un retour à la ligne
          </p>
        </div>
      </main>
    </div>
  )
}
