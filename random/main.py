from flask import Flask, request, jsonify, render_template
from flask_cors import CORS
import sqlite3
import requests
import re

app = Flask(__name__)
CORS(app)

# --- Configuration Mistral ---
MISTRAL_API_KEY = 'mPwmVL2emQPezBRZRb82gCRXUwJFZTVz'
MISTRAL_URL = 'https://api.mistral.ai/v1/chat/completions'

# --- Configuration Paiement (Mobile Money - sandbox) ---
PAYMENT_BASE_URL = 'https://resultcheker-orpin.vercel.app'
PAYMENT_API_KEY = 'sb_b0964c706f7436fa5243efa85b6703da5ce9a59abff3837e'

# --- Base de données ---
def init_db():
    conn = sqlite3.connect('gomboa.db')
    c = conn.cursor()
    c.execute('''CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        nom TEXT, email TEXT UNIQUE, solde INTEGER DEFAULT 5000)''')
    c.execute('''CREATE TABLE IF NOT EXISTS courses (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        nom TEXT, email TEXT,
        depart TEXT, arrivee TEXT, vehicule TEXT, type TEXT,
        prix INTEGER, status TEXT DEFAULT 'en_attente',
        operator TEXT, phone_paiement TEXT, deposit_id TEXT,
        date_creation DATETIME DEFAULT CURRENT_TIMESTAMP)''')
    # Migrations pour les bases existantes (colonnes ajoutées après coup)
    for col, decl in [('operator', 'TEXT'), ('phone_paiement', 'TEXT'), ('deposit_id', 'TEXT')]:
        try:
            c.execute(f'ALTER TABLE courses ADD COLUMN {col} {decl}')
        except sqlite3.OperationalError:
            pass  # la colonne existe déjà
    conn.commit()
    conn.close()

init_db()

# --- Utilitaires ---
def _safe_json(resp):
    try:
        return resp.json()
    except Exception:
        return {'raw_text': resp.text}

def _extract(body, keys):
    """Récupère la première clé présente, en cherchant aussi dans body['data']."""
    if not isinstance(body, dict):
        return None
    for k in keys:
        if body.get(k) not in (None, ''):
            return body.get(k)
    data = body.get('data')
    if isinstance(data, dict):
        for k in keys:
            if data.get(k) not in (None, ''):
                return data.get(k)
    return None

# --- Appel Mistral ---
def call_mistral(prompt):
    try:
        r = requests.post(MISTRAL_URL, headers={
            'Authorization': f'Bearer {MISTRAL_API_KEY}',
            'Content-Type': 'application/json'
        }, json={
            'model': 'mistral-tiny',
            'messages': [{'role': 'user', 'content': prompt}],
            'max_tokens': 20
        }, timeout=5)
        if r.ok:
            return r.json()['choices'][0]['message']['content'].strip()
    except:
        pass
    return None

# --- Routes ---

@app.route('/')
def index():
    return render_template('index.html')

@app.route('/api/prix', methods=['POST'])
def estimer_prix():
    data = request.json
    depart, arrivee, vehicule = data.get('depart'), data.get('arrivee'), data.get('vehicule', 'taxi')
    if not depart or not arrivee:
        return jsonify({'error': 'Champs manquants'}), 400

    prompt = f"Prix estimé d'un trajet en {vehicule} de {depart} à {arrivee} à Douala (FCFA) :"
    reponse = call_mistral(prompt)
    if reponse:
        match = re.search(r'\d+', reponse)
        if match:
            return jsonify({'prix': int(match.group())})

    # Fallback
    base = {'moto':400, 'taxi':600, 'covoiturage':450, 'van':800, 'premium':1000}.get(vehicule, 600)
    prix = base + (len(depart)+len(arrivee)) % 10 * 30
    return jsonify({'prix': max(300, min(8000, prix))})

# --- Paiement Mobile Money ---

@app.route('/api/paiement/initier', methods=['POST'])
def initier_paiement():
    data = request.json or {}
    operator = (data.get('operator') or '').upper()
    phone = data.get('phone')
    amount = data.get('amount')
    product = data.get('productName') or 'Go-Mboa - Course'

    if operator not in ('MOMO', 'OM'):
        return jsonify({'error': "Opérateur invalide (MOMO ou OM)"}), 400
    if not phone or not amount:
        return jsonify({'error': 'Numéro et montant requis'}), 400

    try:
        r = requests.post(
            f'{PAYMENT_BASE_URL}/api/sandbox/v1/deposits',
            headers={
                'Authorization': f'Bearer {PAYMENT_API_KEY}',
                'Content-Type': 'application/json'
            },
            json={
                'operator': operator,
                'phone': str(phone),
                'amount': int(amount),
                'productName': product
            },
            timeout=30
        )
    except requests.RequestException as e:
        return jsonify({'error': f'Connexion au service de paiement échouée: {e}'}), 502

    body = _safe_json(r)
    if not r.ok:
        msg = body.get('message') if isinstance(body, dict) else None
        return jsonify({'error': msg or f'Échec de l\'initiation ({r.status_code})', 'raw': body}), r.status_code

    deposit_id = _extract(body, ['depositId', 'deposit_id', 'id'])
    status = _extract(body, ['status', 'state'])
    return jsonify({'success': True, 'depositId': deposit_id, 'status': status, 'raw': body})

@app.route('/api/paiement/verifier', methods=['POST'])
def verifier_paiement():
    data = request.json or {}
    deposit_id = data.get('depositId')
    if not deposit_id:
        return jsonify({'error': 'depositId requis'}), 400

    try:
        r = requests.post(
            f'{PAYMENT_BASE_URL}/api/sandbox/v1/deposits/check',
            headers={
                'Authorization': f'Bearer {PAYMENT_API_KEY}',
                'Content-Type': 'application/json'
            },
            json={'depositId': deposit_id},
            timeout=30
        )
    except requests.RequestException as e:
        return jsonify({'error': f'Connexion au service de paiement échouée: {e}'}), 502

    body = _safe_json(r)
    if not r.ok:
        msg = body.get('message') if isinstance(body, dict) else None
        return jsonify({'error': msg or f'Échec de la vérification ({r.status_code})', 'raw': body}), r.status_code

    status = _extract(body, ['status', 'state'])
    return jsonify({'success': True, 'depositId': deposit_id, 'status': status, 'raw': body})

@app.route('/api/reserver', methods=['POST'])
def reserver():
    data = request.json
    nom, email, depart, arrivee, vehicule, type_service, prix = (
        data.get('nom'), data.get('email'), data.get('depart'), data.get('arrivee'),
        data.get('vehicule'), data.get('type'), data.get('prix')
    )
    operator = data.get('operator')
    phone_paiement = data.get('phone')
    deposit_id = data.get('depositId')
    status = data.get('status') or 'en_attente'

    if not all([nom, email, depart, arrivee, vehicule, type_service, prix]):
        return jsonify({'error': 'Données incomplètes'}), 400

    conn = sqlite3.connect('gomboa.db')
    c = conn.cursor()
    c.execute('INSERT OR IGNORE INTO users (nom, email) VALUES (?, ?)', (nom, email))
    c.execute('''INSERT INTO courses
        (nom, email, depart, arrivee, vehicule, type, prix, status, operator, phone_paiement, deposit_id)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
        (nom, email, depart, arrivee, vehicule, type_service, prix, status, operator, phone_paiement, deposit_id))

    course_id = c.lastrowid
    conn.commit()
    conn.close()
    return jsonify({'success': True, 'course_id': course_id})

if __name__ == '__main__':
    app.run(debug=True, host='0.0.0.0', port=5000)
