-- Example data for development and UI demos.
-- Run against rag_db AFTER 02_schema.sql:
--   docker exec -i my-postgres psql -U postgres -d rag_db -v ON_ERROR_STOP=1 < database/03_seed.sql
--
-- Demo accounts (passwords are stored as bcrypt hashes):
--   admin@university.dz / admin123   (role: admin)
--   user@university.dz  / user123    (role: user)
--   lina@university.dz  / lina123    (role: user)

TRUNCATE messages, citation, history, documents, users RESTART IDENTITY CASCADE;

INSERT INTO users (name, role, email, password) VALUES
    ('Amina Benali',  'admin', 'admin@university.dz', crypt('admin123', gen_salt('bf', 10))),
    ('Yacine Haddad', 'user',  'user@university.dz',  crypt('user123',  gen_salt('bf', 10))),
    ('Lina Cherif',   'user',  'lina@university.dz',  crypt('lina123',  gen_salt('bf', 10)));

INSERT INTO documents (name, filiere, encadrant, author, year, company, status, uploaded_by) VALUES
    ('Retrieval-Augmented Generation for Academic Search',
     'GI-ILSI', 'Dr. Karim Bensalem', 'Sara Mekki', 2024,
     'Centre de recherche en informatique', 'waiting', 1),
    ('Arabic Handwritten Text Recognition using Deep Learning',
     'IATD', 'Pr. Nadia Mansouri', 'Omar Belkacem', 2023,
     'Laboratoire IA', 'waiting', 1),
    ('Security of IoT Networks: A Survey',
     'GEE', 'Dr. Samir Ould Ali', 'Nour Ait Saadi', 2025,
     'Algerie Telecom', 'waiting', 1),
    ('Optimisation des chaines logistiques par apprentissage par renforcement',
     'GIP', 'Pr. Leila Bouzid', 'Riad Boumediene', 2024,
     'Cevital', 'waiting', 1);

INSERT INTO history (titre, creation_date, user_id) VALUES
    ('Questions sur le RAG',              now() - INTERVAL '3 days', 2),
    ('OCR et deep learning',              now() - INTERVAL '2 days', 2),
    ('Securite des reseaux IoT',          now() - INTERVAL '1 day',  3),
    ('Recherche sur la logistique',       now() - INTERVAL '5 hours', 2);

INSERT INTO citation (document_id, document1, filiere, encadrant, page) VALUES
    (1, 'Retrieval-Augmented Generation for Academic Search', 'GI-ILSI', 'Dr. Karim Bensalem', 12),
    (2, 'Arabic Handwritten Text Recognition using Deep Learning', 'IATD', 'Pr. Nadia Mansouri', 34),
    (3, 'Security of IoT Networks: A Survey', 'GEE', 'Dr. Samir Ould Ali', 7),
    (4, 'Optimisation des chaines logistiques par apprentissage par renforcement', 'GIP', 'Pr. Leila Bouzid', 21);

INSERT INTO messages (id_history, date_creation, message, sender, meta_data) VALUES
    (1, now() - INTERVAL '3 days 10 minutes',
     'Qu''est-ce que le RAG et comment est-il utilise pour la recherche academique ?',
     'human', NULL),
    (1, now() - INTERVAL '3 days 8 minutes',
     'Le RAG (Retrieval-Augmented Generation) combine un moteur de recherche documentaire avec un modele de langage. Les passages pertinents sont d''abord retrouves dans les articles de l''universite, puis transmis au modele qui repond en citant ses sources (page 12).',
     'ai', 1),
    (1, now() - INTERVAL '3 days 2 minutes',
     'Quels sont les avantages par rapport a un moteur de recherche classique ?',
     'human', NULL),
    (1, now() - INTERVAL '3 days',
     'Contrairement a une simple liste de liens, le RAG reformule une reponse synthetique, relie plusieurs documents et affiche les citations (document, filiere, encadrant, page) pour verifier chaque affirmation.',
     'ai', 1),

    (2, now() - INTERVAL '2 days 5 minutes',
     'Comment fonctionne la reconnaissance de texte manuscrit arabe ?',
     'human', NULL),
    (2, now() - INTERVAL '2 days',
     'Le document decrit un pipeline CNN + LSTM entraine sur des images de mots arabes segmentees. La couche CTC evite de segmenter chaque caractere et le modele atteint une bonne precision sur les manuscrits universitaires (page 34).',
     'ai', 2),

    (3, now() - INTERVAL '1 day 3 minutes',
     'Quelles sont les principales menaces sur les reseaux IoT ?',
     'human', NULL),
    (3, now() - INTERVAL '1 day',
     'L''enquete classe les menaces en attaques par deni de service, ecoute passive, usurpation d''identite et attaques sur les firmwares. Elle recommande le chiffrement de bout en bout et la mise a jour reguliere des objets (page 7).',
     'ai', 3),

    (4, now() - INTERVAL '5 hours 2 minutes',
     'Comment le reinforcement learning optimise-t-il les chaines logistiques ?',
     'human', NULL),
    (4, now() - INTERVAL '5 hours',
     'Le modele apprend une politique de reapprovisionnement en simulant la demande et les delais de livraison. Il reduit les couts de stock et les ruptures par rapport aux heuristiques classiques (page 21).',
     'ai', 4);

-- Keep sequences aligned after inserting explicit rows.
SELECT setval(pg_get_serial_sequence('users', 'id'),     (SELECT MAX(id) FROM users));
SELECT setval(pg_get_serial_sequence('documents', 'id'), (SELECT MAX(id) FROM documents));
SELECT setval(pg_get_serial_sequence('history', 'id'),   (SELECT MAX(id) FROM history));
SELECT setval(pg_get_serial_sequence('citation', 'id'),  (SELECT MAX(id) FROM citation));
SELECT setval(pg_get_serial_sequence('messages', 'id'),  (SELECT MAX(id) FROM messages));
