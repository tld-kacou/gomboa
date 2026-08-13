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
        date_creation DATETIME DEFAULT CURRENT_TIMESTAMP)''')
    conn.commit()
    conn.close()

init_db()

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

@app.route('/api/reserver', methods=['POST'])
def reserver():
    data = request.json
    nom, email, depart, arrivee, vehicule, type_service, prix = (
        data.get('nom'), data.get('email'), data.get('depart'), data.get('arrivee'),
        data.get('vehicule'), data.get('type'), data.get('prix')
    )
    if not all([nom, email, depart, arrivee, vehicule, type_service, prix]):
        return jsonify({'error': 'Données incomplètes'}), 400

    conn = sqlite3.connect('gomboa.db')
    c = conn.cursor()
    c.execute('INSERT OR IGNORE INTO users (nom, email) VALUES (?, ?)', (nom, email))
    c.execute('''INSERT INTO courses
        (nom, email, depart, arrivee, vehicule, type, prix)
        VALUES (?, ?, ?, ?, ?, ?, ?)''',
        (nom, email, depart, arrivee, vehicule, type_service, prix))

    course_id = c.lastrowid
    conn.commit()
    conn.close()
    return jsonify({'success': True, 'course_id': course_id})

if __name__ == '__main__':
    app.run(debug=True, port=5000)