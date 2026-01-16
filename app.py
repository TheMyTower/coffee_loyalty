from flask import Flask, render_template, request, jsonify, redirect, url_for, flash
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager, UserMixin, login_user, login_required, logout_user, current_user
from datetime import datetime
from werkzeug.security import generate_password_hash, check_password_hash
import json

app = Flask(__name__)
app.config['SECRET_KEY'] = 'your-secret-key-here' # не храню на гите:)
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///coffee_loyalty.db'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

db = SQLAlchemy(app)
login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = 'login'

# Модели базы данных
class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    login = db.Column(db.String(80), unique=True, nullable=False)
    password = db.Column(db.String(120), nullable=False)
    status = db.Column(db.String(20), default='admin')

class Guest(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    phone_number = db.Column(db.String(20), unique=True, nullable=False)
    name = db.Column(db.String(100), nullable=False)
    birth_date = db.Column(db.Date, nullable=True)
    balance = db.Column(db.Float, default=50.0)
    history = db.Column(db.Text, default='[]')  # JSON строка для хранения истории
    
    def add_history_record(self, action, amount, admin_name):
        """Добавляет запись в историю гостя"""
        history_list = json.loads(self.history)
        record = {
            'date': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
            'action': action,
            'amount': amount,
            'admin': admin_name
        }
        history_list.append(record)
        # Сохраняем только последние 10 записей
        if len(history_list) > 10:
            history_list = history_list[-10:]
        self.history = json.dumps(history_list)
        
        # Также добавляем в общую таблицу истории
        history_record = History(
            guest_id=self.id,
            guest_name=self.name,
            guest_phone=self.phone_number,
            action=action,
            amount=amount,
            admin_name=admin_name
        )
        db.session.add(history_record)

class History(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    guest_id = db.Column(db.Integer, nullable=False)
    guest_name = db.Column(db.String(100), nullable=False)
    guest_phone = db.Column(db.String(20), nullable=False)
    action = db.Column(db.String(50), nullable=False)  # 'add', 'accrue', 'deduct'
    amount = db.Column(db.Float, nullable=False)
    admin_name = db.Column(db.String(80), nullable=False)
    timestamp = db.Column(db.DateTime, default=datetime.now)

@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))

def create_admin_user():
    """Создает администратора по умолчанию"""
    admin = User.query.filter_by(login='admin').first()
    if not admin:
        hashed_password = generate_password_hash('admin')
        admin = User(login='admin', password=hashed_password, status='admin')
        db.session.add(admin)
        db.session.commit()
        print("Администратор создан: login='admin', password='admin'")

# Маршруты
@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form.get('username')
        password = request.form.get('password')
        user = User.query.filter_by(login=username).first()
        
        if user and check_password_hash(user.password, password):
            login_user(user)
            return jsonify({'success': True})
        return jsonify({'success': False, 'error': 'Неверный логин или пароль'})
    return render_template('login.html')

@app.route('/logout')
@login_required
def logout():
    logout_user()
    return redirect(url_for('login'))

@app.route('/')
@login_required
def index():
    return render_template('index.html')

@app.route('/search_guests', methods=['POST'])
@login_required
def search_guests():
    search_term = request.form.get('search', '')
    if search_term:
        # Ищем по последним 4 цифрам или полному номеру
        guests = Guest.query.filter(
            (Guest.phone_number.like(f'%{search_term}')) | 
            (Guest.phone_number.endswith(search_term))
        ).limit(10).all()
    else:
        # Если поиск пустой, показываем последние 10 гостей
        guests = Guest.query.order_by(Guest.id.desc()).limit(10).all()
    
    guests_list = []
    for guest in guests:
        guests_list.append({
            'id': guest.id,
            'phone': guest.phone_number,
            'name': guest.name,
            'balance': guest.balance,
            'birth_date': guest.birth_date.strftime('%Y-%m-%d') if guest.birth_date else ''
        })
    
    return jsonify({'guests': guests_list})

@app.route('/add_guest', methods=['POST'])
@login_required
def add_guest():
    phone = request.form.get('phone')
    name = request.form.get('name')
    birth_date_str = request.form.get('birth_date')
    balance = float(request.form.get('balance', 50))
    
    # Проверяем, существует ли уже гость с таким номером
    existing_guest = Guest.query.filter_by(phone_number=phone).first()
    if existing_guest:
        return jsonify({'success': False, 'error': 'Гость с таким номером уже существует'})
    
    # Преобразуем дату рождения
    birth_date = None
    if birth_date_str:
        try:
            birth_date = datetime.strptime(birth_date_str, '%Y-%m-%d').date()
        except:
            pass
    
    # Создаем нового гостя
    new_guest = Guest(
        phone_number=phone,
        name=name,
        birth_date=birth_date,
        balance=balance
    )
    db.session.add(new_guest)
    db.session.commit()
    
    # Добавляем запись в историю гостя
    new_guest.add_history_record('add', balance, current_user.login)
    db.session.commit()
    
    return jsonify({'success': True})

@app.route('/update_points', methods=['POST'])
@login_required
def update_points():
    guest_id = request.form.get('guest_id')
    operation = request.form.get('operation')  # 'accrue' или 'deduct'
    amount = float(request.form.get('amount', 0))
    
    guest = Guest.query.get(guest_id)
    if not guest:
        return jsonify({'success': False, 'error': 'Гость не найден'})
    
    if operation == 'accrue':
        # Начисляем 5% от суммы покупки
        points_to_add = amount * 0.05
        guest.balance += points_to_add
        action = 'accrue'
        points_amount = points_to_add
    elif operation == 'deduct':
        # Проверяем, достаточно ли баллов
        if guest.balance < amount:
            return jsonify({'success': False, 'error': 'Недостаточно баллов на балансе'})
        guest.balance -= amount
        action = 'deduct'
        points_amount = -amount
    
    # Добавляем запись в историю
    guest.add_history_record(action, points_amount, current_user.login)
    db.session.commit()
    
    return jsonify({'success': True, 'new_balance': guest.balance})

@app.route('/get_guest_history/<int:guest_id>')
@login_required
def get_guest_history(guest_id):
    guest = Guest.query.get(guest_id)
    if guest:
        history = json.loads(guest.history)
        return jsonify({'history': history})
    return jsonify({'history': []})

@app.route('/history')
@login_required
def history_page():
    return render_template('history.html')

@app.route('/get_global_history')
@login_required
def get_global_history():
    history_records = History.query.order_by(History.timestamp.desc()).limit(10).all()
    
    history_list = []
    for record in history_records:
        history_list.append({
            'timestamp': record.timestamp.strftime('%Y-%m-%d %H:%M:%S'),
            'guest_name': record.guest_name,
            'guest_phone': record.guest_phone,
            'action': record.action,
            'amount': record.amount,
            'admin_name': record.admin_name
        })
    
    return jsonify({'history': history_list})

if __name__ == '__main__':
    with app.app_context():
        db.create_all()
        create_admin_user()
    app.run(debug=True)