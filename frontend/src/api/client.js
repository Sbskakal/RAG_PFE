// ---------------------------------------------------------------------------
// Real backend client.
// Vite proxies /api/* to http://127.0.0.1:8000 and strips the /api prefix.
// ---------------------------------------------------------------------------

const BASE = '/api'

export class ApiError extends Error {
  constructor(message, status = 0) {
    super(message)
    this.name = 'ApiError'
    this.status = status
  }
}

function errorMessage(response, data) {
  if (typeof data?.detail === 'string') return data.detail
  if (Array.isArray(data?.detail)) {
    return data.detail.map((item) => item.msg ?? String(item)).join(', ')
  }
  return `Erreur ${response.status}`
}

async function request(path, { method = 'GET', token, body } = {}) {
  const headers = {}
  if (token) headers.Authorization = `Bearer ${token}`

  let payload
  if (body instanceof FormData) {
    payload = body
  } else if (body !== undefined) {
    headers['Content-Type'] = 'application/json'
    payload = JSON.stringify(body)
  }

  let response
  try {
    response = await fetch(`${BASE}${path}`, {
      method,
      headers,
      body: payload,
    })
  } catch {
    throw new ApiError(
      'Impossible de joindre le serveur. Vérifiez que le backend est démarré.',
      0,
    )
  }

  if (response.status === 204) return null

  const text = await response.text()
  let data = null
  if (text) {
    try {
      data = JSON.parse(text)
    } catch {
      data = null
    }
  }

  if (!response.ok) {
    throw new ApiError(errorMessage(response, data), response.status)
  }
  return data
}

// ---------------------------------------------------------------------------
// Auth
// ---------------------------------------------------------------------------

export function login(email, password) {
  return request('/login', {
    method: 'POST',
    body: { email, password },
  })
}

// ---------------------------------------------------------------------------
// Admin - users
// ---------------------------------------------------------------------------

export function listUsers(token, search = '') {
  const query = search.trim()
    ? `?search=${encodeURIComponent(search.trim())}`
    : ''
  return request(`/admin/users${query}`, { token })
}

export function createUser(token, payload) {
  return request('/admin/users', { method: 'POST', token, body: payload })
}

export function updateUser(token, userId, payload) {
  return request(`/admin/users/${userId}`, {
    method: 'PATCH',
    token,
    body: payload,
  })
}

export function deleteUser(token, userId) {
  return request(`/admin/users/${userId}`, { method: 'DELETE', token })
}

// ---------------------------------------------------------------------------
// Admin - documents
// ---------------------------------------------------------------------------

export function listDocuments(token, search = '') {
  const query = search.trim()
    ? `?search=${encodeURIComponent(search.trim())}`
    : ''
  return request(`/admin/documents${query}`, { token })
}

export function createDocument(token, payload) {
  return request('/admin/documents', { method: 'POST', token, body: payload })
}

export function updateDocument(token, documentId, payload) {
  return request(`/admin/documents/${documentId}`, {
    method: 'PATCH',
    token,
    body: payload,
  })
}

export function deleteDocument(token, documentId) {
  return request(`/admin/documents/${documentId}`, {
    method: 'DELETE',
    token,
  })
}

// Creates a document and stores the PDF binary in PostgreSQL (/add).
export function uploadDocument(
  token,
  { file, name, filiere, encadrant, author, year, company, status },
) {
  const form = new FormData()
  form.append('file', file)
  form.append('name', name)
  form.append('filiere', filiere)
  form.append('encadrant', encadrant)
  form.append('author', author)
  form.append('year', String(year))
  if (company) form.append('company', company)
  form.append('status', status || 'waiting')
  return request('/add', { method: 'POST', token, body: form })
}

// Replaces (or attaches) the PDF of an existing document.
export function replaceDocumentFile(token, documentId, file) {
  const form = new FormData()
  form.append('file', file)
  return request(`/admin/documents/${documentId}/file`, {
    method: 'PUT',
    token,
    body: form,
  })
}

export async function downloadDocumentFile(token, documentId) {
  let response
  try {
    response = await fetch(`${BASE}/admin/documents/${documentId}/file`, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    })
  } catch {
    throw new ApiError(
      'Impossible de joindre le serveur. Vérifiez que le backend est démarré.',
      0,
    )
  }

  if (!response.ok) {
    let data = null
    try {
      data = await response.json()
    } catch {
      data = null
    }
    throw new ApiError(errorMessage(response, data), response.status)
  }
  return response.blob()
}
