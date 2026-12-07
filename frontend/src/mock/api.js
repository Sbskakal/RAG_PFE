// ---------------------------------------------------------------------------
// Frontend-only mock API.
//
// Every function mirrors the FastAPI contract in backend/main.py so this
// module can later be replaced by real fetch() calls. Data is persisted in
// localStorage, which makes the demo CRUD survive a refresh.
//
// DEMO ONLY: passwords are kept client-side. Remove this module once the
// backend endpoints are implemented.
// ---------------------------------------------------------------------------

const DB_KEY = 'rag_mock_db_v1'
const MINUTE = 60 * 1000
const HOUR = 60 * MINUTE
const DAY = 24 * HOUR

const ago = (ms) => new Date(Date.now() - ms).toISOString()

export const DEMO_ACCOUNTS = [
  { label: 'Administrateur', email: 'admin@ensam.edu.ma', password: 'admin123' },
  { label: 'Utilisateur', email: 'user@ensam.edu.ma', password: 'user123' },
]

function seedDb() {
  const users = [
    {
      id: 1,
      name: 'Amina Benali',
      role: 'admin',
      email: 'admin@ensam.edu.ma',
      password: 'admin123',
      created_at: ago(120 * DAY),
    },
    {
      id: 2,
      name: 'Yacine Haddad',
      role: 'user',
      email: 'user@ensam.edu.ma',
      password: 'user123',
      created_at: ago(90 * DAY),
    },
    {
      id: 3,
      name: 'Lina Cherif',
      role: 'user',
      email: 'lina@ensam.edu.ma',
      password: 'lina123',
      created_at: ago(60 * DAY),
    },
  ]

  const documents = [
    {
      id: 1,
      name: 'Retrieval-Augmented Generation for Academic Search',
      filiere: 'GI-ILSI',
      encadrant: 'Dr. Karim Bensalem',
      file_path: '/uploads/rag_academic_search.pdf',
      file_name: 'rag_academic_search.pdf',
      file_size: 1342000,
      uploaded_at: ago(45 * DAY),
      uploaded_by: 1,
    },
    {
      id: 2,
      name: 'Arabic Handwritten Text Recognition using Deep Learning',
      filiere: 'IATD',
      encadrant: 'Pr. Nadia Mansouri',
      file_path: '/uploads/arabic_ocr.pdf',
      file_name: 'arabic_ocr.pdf',
      file_size: 2180000,
      uploaded_at: ago(30 * DAY),
      uploaded_by: 1,
    },
    {
      id: 3,
      name: 'Security of IoT Networks: A Survey',
      filiere: 'GEE',
      encadrant: 'Dr. Samir Ould Ali',
      file_path: '/uploads/iot_security.pdf',
      file_name: 'iot_security.pdf',
      file_size: 980000,
      uploaded_at: ago(18 * DAY),
      uploaded_by: 1,
    },
    {
      id: 4,
      name: 'Optimisation des chaînes logistiques par apprentissage par renforcement',
      filiere: 'GIP',
      encadrant: 'Pr. Leila Bouzid',
      file_path: '/uploads/rl_logistics.pdf',
      file_name: 'rl_logistics.pdf',
      file_size: 1540000,
      uploaded_at: ago(9 * DAY),
      uploaded_by: 1,
    },
  ]

  const citations = [
    {
      id: 1,
      document_id: 1,
      document1: 'Retrieval-Augmented Generation for Academic Search',
      filiere: 'GI-ILSI',
      encadrant: 'Dr. Karim Bensalem',
      page: 12,
    },
    {
      id: 2,
      document_id: 2,
      document1: 'Arabic Handwritten Text Recognition using Deep Learning',
      filiere: 'IATD',
      encadrant: 'Pr. Nadia Mansouri',
      page: 34,
    },
    {
      id: 3,
      document_id: 3,
      document1: 'Security of IoT Networks: A Survey',
      filiere: 'GEE',
      encadrant: 'Dr. Samir Ould Ali',
      page: 7,
    },
    {
      id: 4,
      document_id: 4,
      document1: 'Optimisation des chaînes logistiques par apprentissage par renforcement',
      filiere: 'GIP',
      encadrant: 'Pr. Leila Bouzid',
      page: 21,
    },
  ]

  const histories = [
    {
      id: 1,
      titre: 'Questions sur le RAG',
      creation_date: ago(3 * DAY + 12 * MINUTE),
      user_id: 2,
    },
    {
      id: 2,
      titre: 'OCR et deep learning',
      creation_date: ago(2 * DAY + 8 * MINUTE),
      user_id: 2,
    },
    {
      id: 3,
      titre: 'Sécurité des réseaux IoT',
      creation_date: ago(1 * DAY + 6 * MINUTE),
      user_id: 3,
    },
    {
      id: 4,
      titre: 'Recherche sur la logistique',
      creation_date: ago(5 * HOUR + 4 * MINUTE),
      user_id: 2,
    },
  ]

  const messages = [
    {
      id: 1,
      id_history: 1,
      date_creation: ago(3 * DAY + 10 * MINUTE),
      message:
        "Qu'est-ce que le RAG et comment est-il utilisé pour la recherche académique ?",
      sender: 'human',
      meta_data: null,
    },
    {
      id: 2,
      id_history: 1,
      date_creation: ago(3 * DAY + 8 * MINUTE),
      message:
        "Le RAG (Retrieval-Augmented Generation) combine un moteur de recherche documentaire avec un modèle de langage. Les passages pertinents sont d'abord retrouvés dans les articles de l'université, puis transmis au modèle qui répond en citant ses sources (page 12).",
      sender: 'ai',
      meta_data: 1,
    },
    {
      id: 3,
      id_history: 1,
      date_creation: ago(3 * DAY + 2 * MINUTE),
      message:
        'Quels sont les avantages par rapport à un moteur de recherche classique ?',
      sender: 'human',
      meta_data: null,
    },
    {
      id: 4,
      id_history: 1,
      date_creation: ago(3 * DAY),
      message:
        "Contrairement à une simple liste de liens, le RAG reformule une réponse synthétique, relie plusieurs documents et affiche les citations (document, filière, encadrant, page) pour vérifier chaque affirmation (page 12).",
      sender: 'ai',
      meta_data: 1,
    },
    {
      id: 5,
      id_history: 2,
      date_creation: ago(2 * DAY + 5 * MINUTE),
      message: 'Comment fonctionne la reconnaissance de texte manuscrit arabe ?',
      sender: 'human',
      meta_data: null,
    },
    {
      id: 6,
      id_history: 2,
      date_creation: ago(2 * DAY),
      message:
        "Le document décrit un pipeline CNN + LSTM entraîné sur des images de mots arabes segmentées. La couche CTC évite de segmenter chaque caractère et le modèle atteint une bonne précision sur les manuscrits universitaires (page 34).",
      sender: 'ai',
      meta_data: 2,
    },
    {
      id: 7,
      id_history: 3,
      date_creation: ago(1 * DAY + 3 * MINUTE),
      message: 'Quelles sont les principales menaces sur les réseaux IoT ?',
      sender: 'human',
      meta_data: null,
    },
    {
      id: 8,
      id_history: 3,
      date_creation: ago(1 * DAY),
      message:
        "L'enquête classe les menaces en attaques par déni de service, écoute passive, usurpation d'identité et attaques sur les firmwares. Elle recommande le chiffrement de bout en bout et la mise à jour régulière des objets (page 7).",
      sender: 'ai',
      meta_data: 3,
    },
    {
      id: 9,
      id_history: 4,
      date_creation: ago(5 * HOUR + 2 * MINUTE),
      message:
        'Comment le reinforcement learning optimise-t-il les chaînes logistiques ?',
      sender: 'human',
      meta_data: null,
    },
    {
      id: 10,
      id_history: 4,
      date_creation: ago(5 * HOUR),
      message:
        'Le modèle apprend une politique de réapprovisionnement en simulant la demande et les délais de livraison. Il réduit les coûts de stock et les ruptures par rapport aux heuristiques classiques (page 21).',
      sender: 'ai',
      meta_data: 4,
    },
  ]

  return {
    users,
    documents,
    citations,
    histories,
    messages,
    seq: {
      users: 4,
      documents: 5,
      citations: 5,
      histories: 5,
      messages: 11,
    },
  }
}

function loadDb() {
  try {
    const raw = localStorage.getItem(DB_KEY)
    if (raw) return JSON.parse(raw)
  } catch {
    // Fall through to a fresh seed.
  }
  const db = seedDb()
  saveDb(db)
  return db
}

function saveDb(db) {
  try {
    localStorage.setItem(DB_KEY, JSON.stringify(db))
  } catch {
    // The in-memory object still works for the current session.
  }
}

function delay(ms = 220) {
  return new Promise((resolve) => setTimeout(resolve, ms))
}

function stripUser({ password, ...publicUser }) {
  return publicUser
}

function findHistory(db, historyId, userId) {
  return db.histories.find(
    (history) => history.id === historyId && history.user_id === userId,
  )
}

// ---------------------------------------------------------------------------
// Auth
// ---------------------------------------------------------------------------

export async function login(email, password) {
  await delay(450)
  const db = loadDb()
  const user = db.users.find(
    (candidate) => candidate.email.toLowerCase() === email.trim().toLowerCase(),
  )
  if (!user || user.password !== password) {
    throw new Error('Email ou mot de passe incorrect.')
  }
  return {
    access_token: `mock.${user.id}.${Date.now()}`,
    token_type: 'bearer',
    user: stripUser(user),
  }
}

// ---------------------------------------------------------------------------
// Histories
// ---------------------------------------------------------------------------

export async function getHistories(userId) {
  await delay(160)
  const db = loadDb()
  return db.histories
    .filter((history) => history.user_id === userId)
    .sort((a, b) => new Date(b.creation_date) - new Date(a.creation_date))
}

export async function createHistory(userId, titre) {
  await delay(140)
  const db = loadDb()
  const history = {
    id: db.seq.histories++,
    titre: titre?.trim() || 'Nouvelle discussion',
    creation_date: new Date().toISOString(),
    user_id: userId,
  }
  db.histories.push(history)
  saveDb(db)
  return history
}

export async function renameHistory(historyId, titre) {
  await delay(140)
  const db = loadDb()
  const history = db.histories.find((item) => item.id === historyId)
  if (!history) throw new Error('Discussion introuvable.')
  history.titre = titre.trim() || history.titre
  saveDb(db)
  return history
}

export async function deleteHistory(historyId) {
  await delay(150)
  const db = loadDb()
  db.histories = db.histories.filter((history) => history.id !== historyId)
  db.messages = db.messages.filter((message) => message.id_history !== historyId)
  saveDb(db)
}

// ---------------------------------------------------------------------------
// Messages
// ---------------------------------------------------------------------------

export async function getMessages(historyId) {
  await delay(150)
  const db = loadDb()
  return db.messages
    .filter((message) => message.id_history === historyId)
    .sort((a, b) => new Date(a.date_creation) - new Date(b.date_creation))
    .map((message) => ({
      ...message,
      citation:
        db.citations.find((citation) => citation.id === message.meta_data) ?? null,
    }))
}

const ANSWER_RULES = [
  {
    test: /(rag|retrieval|recherche augment)/i,
    citationId: 1,
    text:
      "Le RAG (Retrieval-Augmented Generation) combine un moteur de recherche documentaire avec un modèle de langage. Les passages pertinents sont d'abord retrouvés dans les mémoires indexés, puis transmis au modèle qui répond en citant ses sources.",
  },
  {
    test: /(ocr|manuscrit|arabe|reconnaissance)/i,
    citationId: 2,
    text:
      "Le mémoire décrit un pipeline CNN + LSTM entraîné sur des images de mots arabes segmentées. La couche CTC évite de segmenter chaque caractère et le modèle atteint une bonne précision sur les manuscrits universitaires.",
  },
  {
    test: /(iot|sécurité|securite|menace|réseau|reseau)/i,
    citationId: 3,
    text:
      "L'enquête classe les menaces en attaques par déni de service, écoute passive, usurpation d'identité et attaques sur les firmwares. Elle recommande le chiffrement de bout en bout et la mise à jour régulière des objets.",
  },
  {
    test: /(logisti|stock|renforcement|approvision|chaîne|chaine)/i,
    citationId: 4,
    text:
      "Le modèle apprend une politique de réapprovisionnement en simulant la demande et les délais de livraison. Il réduit les coûts de stock et les ruptures par rapport aux heuristiques classiques.",
  },
]

function buildAnswer(question, db, fallbackCitationId = 1) {
  const rule = ANSWER_RULES.find((candidate) => candidate.test.test(question))
  const citationId = rule?.citationId ?? fallbackCitationId
  const citation =
    db.citations.find((item) => item.id === citationId) ?? db.citations[0] ?? null
  const text =
    rule?.text ??
    `D'après les mémoires indexés, voici l'élément le plus pertinent que j'ai retrouvé. La réponse s'appuie sur « ${citation?.document1 ?? 'un document indexé'} »${citation?.page ? `, page ${citation.page}` : ''}. Précisez votre question pour que je retrouve un passage plus ciblé.`
  return { text, citation }
}

export async function sendMessage({ historyId, text, user }) {
  const db = loadDb()
  const question = text.trim()
  if (!question) throw new Error('Le message est vide.')

  let history = historyId ? findHistory(db, historyId, user.id) : null
  if (!history) {
    if (historyId) throw new Error('Discussion introuvable.')
    const title =
      question.length > 60 ? `${question.slice(0, 57)}…` : question
    history = {
      id: db.seq.histories++,
      titre: title,
      creation_date: new Date().toISOString(),
      user_id: user.id,
    }
    db.histories.push(history)
  }

  const userMessage = {
    id: db.seq.messages++,
    id_history: history.id,
    date_creation: new Date().toISOString(),
    message: question,
    sender: 'human',
    meta_data: null,
  }
  db.messages.push(userMessage)
  saveDb(db)

  await delay(750 + Math.random() * 450)

  const previousAi = db.messages
    .filter((message) => message.id_history === history.id && message.sender === 'ai')
    .at(-1)
  const answer = buildAnswer(question, db, previousAi?.meta_data ?? 1)

  const aiMessage = {
    id: db.seq.messages++,
    id_history: history.id,
    date_creation: new Date().toISOString(),
    message: answer.text,
    sender: 'ai',
    meta_data: answer.citation?.id ?? null,
  }
  db.messages.push(aiMessage)
  saveDb(db)

  return {
    history,
    historyId: history.id,
    userMessage: { ...userMessage, citation: null },
    answer: { ...aiMessage, citation: answer.citation },
  }
}

export async function appendRetrievalMessages({
  historyId,
  text,
  user,
  answer = '',
  results = [],
}) {
  const db = loadDb()
  const question = text.trim()
  if (!question) throw new Error('Le message est vide.')

  let history = historyId ? findHistory(db, historyId, user.id) : null
  if (!history) {
    if (historyId) throw new Error('Discussion introuvable.')
    const title =
      question.length > 60 ? `${question.slice(0, 57)}…` : question
    history = {
      id: db.seq.histories++,
      titre: title,
      creation_date: new Date().toISOString(),
      user_id: user.id,
    }
    db.histories.push(history)
  }

  const userMessage = {
    id: db.seq.messages++,
    id_history: history.id,
    date_creation: new Date().toISOString(),
    message: question,
    sender: 'human',
    meta_data: null,
  }
  db.messages.push(userMessage)

  const answerText =
    (answer || '').trim() ||
    (results.length
      ? results.length === 1
        ? 'J’ai trouvé un passage pertinent dans les documents indexés :'
        : `J’ai trouvé ${results.length} passages pertinents dans les documents indexés :`
      : "Je n’ai trouvé aucun passage pertinent dans les documents indexés. Essayez de reformuler ou d’indexer davantage de mémoires.")

  const aiMessage = {
    id: db.seq.messages++,
    id_history: history.id,
    date_creation: new Date(Date.now() + 1).toISOString(),
    message: answerText,
    sender: 'ai',
    meta_data: null,
    retrieval: results,
  }
  db.messages.push(aiMessage)
  saveDb(db)

  return {
    history,
    historyId: history.id,
    userMessage: { ...userMessage, citation: null },
    answer: { ...aiMessage, citation: null },
  }
}

export async function updateMessage({ messageId, message, userId }) {
  await delay(170)
  const db = loadDb()
  const target = db.messages.find((item) => item.id === messageId)
  if (!target) throw new Error('Message introuvable.')
  const history = findHistory(db, target.id_history, userId)
  if (!history) throw new Error('Accès refusé.')
  if (target.sender !== 'human') {
    throw new Error('Seuls les messages de l’utilisateur peuvent être modifiés.')
  }
  target.message = message
  // Preserve the human -> ai -> human alternation: drop the rest of the branch.
  db.messages = db.messages.filter(
    (item) => !(item.id_history === target.id_history && item.id > target.id),
  )
  saveDb(db)
}

export async function deleteMessage({ messageId, userId }) {
  await delay(150)
  const db = loadDb()
  const target = db.messages.find((item) => item.id === messageId)
  if (!target) throw new Error('Message introuvable.')
  const history = findHistory(db, target.id_history, userId)
  if (!history) throw new Error('Accès refusé.')
  db.messages = db.messages.filter(
    (item) => !(item.id_history === target.id_history && item.id >= target.id),
  )
  saveDb(db)
}

// ---------------------------------------------------------------------------
// Admin - users
// ---------------------------------------------------------------------------

export async function listUsers(search = '') {
  await delay(150)
  const db = loadDb()
  const query = search.trim().toLowerCase()
  return db.users
    .filter(
      (user) =>
        !query ||
        user.name.toLowerCase().includes(query) ||
        user.email.toLowerCase().includes(query),
    )
    .sort((a, b) => a.id - b.id)
    .map(stripUser)
}

export async function createUser(payload) {
  await delay(200)
  const db = loadDb()
  const name = payload.name?.trim()
  const email = payload.email?.trim().toLowerCase()
  if (!name || !email || !payload.password) {
    throw new Error('Nom, email et mot de passe sont obligatoires.')
  }
  if (db.users.some((user) => user.email.toLowerCase() === email)) {
    throw new Error('Cet email est déjà utilisé.')
  }
  const user = {
    id: db.seq.users++,
    name,
    email,
    role: payload.role === 'admin' ? 'admin' : 'user',
    password: payload.password,
    created_at: new Date().toISOString(),
  }
  db.users.push(user)
  saveDb(db)
  return stripUser(user)
}

export async function updateUser(userId, payload) {
  await delay(200)
  const db = loadDb()
  const user = db.users.find((item) => item.id === userId)
  if (!user) throw new Error('Utilisateur introuvable.')

  if (payload.name !== undefined) {
    if (!payload.name.trim()) throw new Error('Le nom est obligatoire.')
    user.name = payload.name.trim()
  }
  if (payload.email !== undefined) {
    const email = payload.email.trim().toLowerCase()
    if (!email) throw new Error('L’email est obligatoire.')
    if (db.users.some((item) => item.id !== userId && item.email.toLowerCase() === email)) {
      throw new Error('Cet email est déjà utilisé.')
    }
    user.email = email
  }
  if (payload.role !== undefined) user.role = payload.role
  if (payload.password) user.password = payload.password

  saveDb(db)
  return stripUser(user)
}

export async function deleteUser(userId) {
  await delay(180)
  const db = loadDb()
  db.users = db.users.filter((user) => user.id !== userId)
  const remainingHistoryIds = new Set(
    db.histories
      .filter((history) => history.user_id !== userId)
      .map((history) => history.id),
  )
  db.histories = db.histories.filter((history) => history.user_id !== userId)
  db.messages = db.messages.filter((message) =>
    remainingHistoryIds.has(message.id_history),
  )
  saveDb(db)
}

// ---------------------------------------------------------------------------
// Admin - documents
// ---------------------------------------------------------------------------

export async function listDocuments(search = '') {
  await delay(150)
  const db = loadDb()
  const query = search.trim().toLowerCase()
  return db.documents
    .filter(
      (document) =>
        !query ||
        document.name.toLowerCase().includes(query) ||
        document.filiere.toLowerCase().includes(query) ||
        document.encadrant.toLowerCase().includes(query),
    )
    .sort((a, b) => new Date(b.uploaded_at) - new Date(a.uploaded_at))
}

export async function createDocument(payload, adminId) {
  await delay(200)
  const db = loadDb()
  if (
    !payload.name?.trim() ||
    !payload.filiere?.trim() ||
    !payload.encadrant?.trim()
  ) {
    throw new Error('Tous les champs sont obligatoires.')
  }
  const document = {
    id: db.seq.documents++,
    name: payload.name.trim(),
    filiere: payload.filiere.trim(),
    encadrant: payload.encadrant.trim(),
    file_path: null,
    file_name: payload.file_name ?? null,
    file_size: payload.file_size ?? null,
    uploaded_at: new Date().toISOString(),
    uploaded_by: adminId,
  }
  db.documents.push(document)
  saveDb(db)
  return document
}

export async function updateDocument(documentId, payload) {
  await delay(200)
  const db = loadDb()
  const document = db.documents.find((item) => item.id === documentId)
  if (!document) throw new Error('Document introuvable.')

  if (payload.name !== undefined) {
    if (!payload.name.trim()) throw new Error('Le nom est obligatoire.')
    document.name = payload.name.trim()
  }
  if (payload.filiere !== undefined) {
    if (!payload.filiere.trim()) throw new Error('La filière est obligatoire.')
    document.filiere = payload.filiere.trim()
  }
  if (payload.encadrant !== undefined) {
    if (!payload.encadrant.trim()) throw new Error('L’encadrant est obligatoire.')
    document.encadrant = payload.encadrant.trim()
  }
  if (payload.file_name !== undefined) document.file_name = payload.file_name
  if (payload.file_size !== undefined) document.file_size = payload.file_size

  saveDb(db)
  return document
}

export async function deleteDocument(documentId) {
  await delay(180)
  const db = loadDb()
  db.documents = db.documents.filter((document) => document.id !== documentId)
  // Citations keep their text snapshot, exactly like ON DELETE SET NULL.
  db.citations.forEach((citation) => {
    if (citation.document_id === documentId) citation.document_id = null
  })
  saveDb(db)
}
