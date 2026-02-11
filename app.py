from flask import Flask, render_template, request
from flask_socketio import SocketIO, emit
import random
from datetime import datetime

app = Flask(__name__)
app.config['SECRET_KEY'] = 'secret!'
socketio = SocketIO(app, cors_allowed_origins="*")

ITEMS = ['Nai', 'Bầu', 'Gà', 'Cá', 'Cua', 'Tôm']
users = {}            
player_balances = {}  
current_bets = {}     

# --- THÊM TIỀN NHÀ CÁI ---
house_balance = 50000 

def send_leaderboard():
    # 1. Lấy danh sách người chơi
    ranking = []
    for sid, name in users.items():
        balance = player_balances.get(sid, 0)
        ranking.append({'name': name, 'balance': balance, 'is_house': False})
    
    # 2. Thêm Nhà cái vào đua top
    ranking.append({'name': '👑 NHÀ CÁI', 'balance': house_balance, 'is_house': True})
    
    # 3. Sắp xếp từ cao xuống thấp
    ranking.sort(key=lambda x: x['balance'], reverse=True)
    
    # 4. Lấy Top 5 để hiển thị
    top_5 = ranking[:5]
    
    # 5. Gửi cho tất cả mọi người
    emit('update_leaderboard', top_5, broadcast=True)

@app.route('/host')
def host(): return render_template('host.html')

@app.route('/')
def player(): return render_template('player.html')

def broadcast_log(text, type='system'):
    time_str = datetime.now().strftime("%H:%M")
    emit('new_message', {'time': time_str, 'text': text, 'type': type}, broadcast=True)

@socketio.on('register')
def handle_register(data):
    name = data['name']
    users[request.sid] = name
    if request.sid not in player_balances: player_balances[request.sid] = 10000
    
    emit('update_balance', {'balance': player_balances[request.sid]})
    # Gửi tiền nhà cái hiện tại cho người mới vào thấy
    emit('update_house_money', {'money': house_balance}) 
    broadcast_log(f"👋 {name} đã vào sòng", 'system')

@socketio.on('place_bet')
def handle_bet(data):
    sid = request.sid
    
    # 1. Chuyển đổi và kiểm tra dữ liệu đầu vào
    try:
        amount = int(data['amount'])
    except ValueError:
        return # Chặn nếu gửi chữ thay vì số

    name = users.get(sid, "Ai đó")

    # --- CHẶN SỐ ÂM (ANTI-CHEAT) ---
    if amount <= 0:
        # Nếu đặt <= 0, ta coi như bằng 0 và không làm gì cả
        # Đồng thời báo động cho cả sòng biết bộ mặt thật
        broadcast_log(f"⚠️ {name} định lừa đảo đặt số âm ({amount})! Bỉ ổi vô liêm sỉ!", 'loss')
        return # Dừng hàm ngay lập tức (Return), không chạy lệnh trừ tiền bên dưới
    # -------------------------------

    # 2. Kiểm tra số dư (Phải đủ tiền mới cho đặt)
    if player_balances.get(sid, 0) < amount: 
        # (Tuỳ chọn) Báo cho riêng người đó biết là nghèo quá
        emit('new_message', {'time': '', 'text': "Không đủ tiền bạn ơi!", 'type': 'system'}, to=sid)
        return
    
    # 3. Trừ tiền và ghi nhận cược (Code cũ)
    mascot = data['mascot']
    player_balances[sid] -= amount
    
    if sid not in current_bets: current_bets[sid] = {}
    current_bets[sid][mascot] = current_bets[sid].get(mascot, 0) + amount
    
    emit('update_balance', {'balance': player_balances[sid]})
    emit('update_host_view', current_bets, broadcast=True)
    
    broadcast_log(f"💰 {name} đặt {amount} vào {mascot}", 'bet')

    # Cập nhật BXH vì tiền vừa bị trừ
    send_leaderboard()

@socketio.on('roll_dice')
def handle_roll():
    global house_balance
    results = random.choices(ITEMS, k=3)
    
    broadcast_log(f"🎲 KẾT QUẢ: {', '.join(results)}", 'result')
    emit('game_result', {'dice': results}, broadcast=True)

    total_payout = 0 
    total_revenue = 0 

    # 1. Tính toán trả thưởng
    for sid, bets in current_bets.items():
        name = users.get(sid, "Ai đó")
        user_bet_total = sum(bets.values()) 
        total_revenue += user_bet_total     
        
        user_winnings = 0 

        for mascot, amount in bets.items():
            count = results.count(mascot)
            if count > 0:
                user_winnings += amount + (amount * count)
        
        total_payout += user_winnings

        net_change = user_winnings - user_bet_total
        
        if user_winnings > 0:
            player_balances[sid] += user_winnings
            emit('update_balance', {'balance': player_balances[sid]}, to=sid)

        if net_change > 0:
            broadcast_log(f"🟢 {name} ăn {net_change}", 'win')
        elif net_change < 0:
            broadcast_log(f"🔴 {name} mất {abs(net_change)}", 'loss')
        else:
            broadcast_log(f"⚪ {name} huề vốn", 'system')

    # 2. Cập nhật tiền Nhà Cái
    round_profit = total_revenue - total_payout
    house_balance += round_profit

    emit('update_house_money', {'money': house_balance}, broadcast=True)

    if round_profit > 0:
        broadcast_log(f"🏦 Nhà cái lời: +{round_profit}", 'house-win')
    elif round_profit < 0:
        broadcast_log(f"💸 Nhà cái lỗ: {round_profit}", 'house-loss')

    if house_balance <= 0:
        broadcast_log("🔥🚨 NHÀ CÁI CHÁY TÚI RỒI! 🚨🔥", 'bankrupt')
        emit('bankrupt_alert', broadcast=True)

    current_bets.clear()
    
    # QUAN TRỌNG: Gọi hàm này để cập nhật lại thứ hạng sau khi cộng tiền thắng
    send_leaderboard()

    


@socketio.on('send_chat')
def handle_chat(data):
    # Lấy tên user, nếu là host (không có trong dict users) thì để là "Host"
    name = users.get(request.sid, "Host 👑") 
    msg = data['message']
    
    # Gửi tin nhắn chat lại cho tất cả mọi người
    # type='chat' để hiển thị màu đen bình thường
    emit('new_message', {
        'time': datetime.now().strftime("%H:%M"), 
        'text': f"{name}: {msg}", 
        'type': 'chat'
    }, broadcast=True)

if __name__ == '__main__':
    socketio.run(app, debug=True, allow_unsafe_werkzeug=True)