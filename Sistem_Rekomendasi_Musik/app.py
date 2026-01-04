from flask import Flask, render_template, request, redirect, url_for, session
import pandas as pd
import os
import re  # Import library untuk validasi karakter menggunakan regex
from difflib import get_close_matches  # Import library untuk mendeteksi kemiripan teks

app = Flask(__name__)
app.secret_key = 'kunci_rahasia_musik' # Kunci untuk mengamankan data session user

DATA_FILE = 'music_full_data.csv' # File sumber katalog musik (hasil crawling)
RATING_FILE = 'user_ratings.csv' # File penyimpan data rating dari user

# --- FUNGSI HELPER (LOGIKA INTI) ---

# Fungsi untuk mengambil seluruh data katalog musik dari file CSV
def get_full_data():
    if os.path.exists(DATA_FILE) and os.path.getsize(DATA_FILE) > 0:
        return pd.read_csv(DATA_FILE)
    return pd.DataFrame()

# Fungsi inti algoritma rekomendasi menggunakan User-Based Collaborative Filtering (Pearson Correlation)
def get_recommendations(current_user):
    if not os.path.exists(RATING_FILE): return []
    df_r = pd.read_csv(RATING_FILE)
    
    # Validasi: butuh minimal 2 user berbeda agar sistem rekomendasi bisa membandingkan selera
    if len(df_r['user'].unique()) < 2: return []
    if current_user not in df_r['user'].values: return []

    # Membuat matrix user-item untuk keperluan perhitungan korelasi
    matrix = df_r.pivot_table(index='user', columns='album', values='rating')
    matrix_filled = matrix.fillna(0)
    
    # Menghitung derajat kemiripan antar pengguna menggunakan rumus Pearson melalui fungsi .corr()
    user_similarity = matrix_filled.T.corr() 
    
    if current_user not in user_similarity.columns: return []

    # Mencari Top-5 tetangga (users) yang memiliki selera paling mirip dengan user aktif
    similar_users = user_similarity[current_user].sort_values(ascending=False)
    top_neighbors = similar_users[1:6] 

    recommended_album_names = []
    user_already_rated = df_r[df_r['user'] == current_user]['album'].unique()

    # Iterasi data dari tetangga terdekat untuk menemukan album favorit mereka yang belum ditonton user aktif
    for neighbor, score in top_neighbors.items():
        if score > 0: # Hanya memproses user dengan korelasi positif
            neighbor_favs = df_r[
                (df_r['user'] == neighbor) & 
                (df_r['rating'] >= 4) & 
                (~df_r['album'].isin(user_already_rated))
            ]['album'].tolist()
            
            recommended_album_names.extend(neighbor_favs)

    # Menghapus duplikasi album yang muncul dari beberapa tetangga berbeda
    unique_recs = list(set(recommended_album_names))
    
    if not unique_recs: return []
    
    # Mengambil detail informasi album (gambar, artis) dari database utama berdasarkan nama album hasil rekomendasi
    df_all = get_full_data().drop_duplicates('album_name')
    final_recs = df_all[df_all['album_name'].isin(unique_recs)]
    
    # Memberikan maksimal 5 album secara acak dari kumpulan kandidat rekomendasi
    return final_recs.sample(n=min(len(final_recs), 5)).to_dict('records')

# --- ROUTES / HALAMAN ---

# Fungsi untuk menangani login user, validasi karakter, dan pengecekan kemiripan nama user
@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        user_input = request.form.get('username', '').strip().lower()
        # Validasi regex: hanya huruf kecil, panjang 3-15 karakter
        if not re.match("^[a-z]{3,15}$", user_input):
            error = "Username harus berupa HURUF saja (3-15 karakter), tanpa angka atau spasi."
            return render_template('login.html', error=error)

        # Mencegah duplikasi user dengan nama yang hampir mirip (typo prevention)
        if os.path.exists(RATING_FILE):
            df_r = pd.read_csv(RATING_FILE)
            existing_users = df_r['user'].unique().tolist()
            matches = get_close_matches(user_input, existing_users, n=1, cutoff=0.8)
            if matches and matches[0] != user_input:
                error = f"Nama '{user_input}' terlalu mirip dengan user '{matches[0]}'."
                return render_template('login.html', error=error)

        session['user'] = user_input
        return redirect(url_for('index'))
    return render_template('login.html')

# Fungsi halaman utama: menampilkan katalog, hasil pencarian, dan logika pengecekan status rating user
@app.route('/')
def index():
    if 'user' not in session: return redirect(url_for('login'))
    df = get_full_data()
    if df.empty: return "Data kosong. Jalankan crawling dulu."
    
    # Mengambil daftar album yang sudah dirating oleh user yang sedang login
    rated_albums = []
    if os.path.exists(RATING_FILE):
        df_r = pd.read_csv(RATING_FILE)
        rated_albums = df_r[df_r['user'] == session['user']]['album'].tolist()
    
    # Logika pengecekan Edge Case: apakah user sudah merating seluruh album di katalog
    total_albums_in_db = len(df['album_name'].unique())
    all_rated = len(rated_albums) >= total_albums_in_db
    
    # Fitur pencarian album atau artis
    query = request.args.get('search')
    if query:
        df_filtered = df[df['album_name'].str.contains(query, case=False, na=False) | 
                         df['artist'].str.contains(query, case=False, na=False)]
        albums = df_filtered.drop_duplicates('album_name').to_dict('records')
    else:
        albums = df.dropna(subset=['album_name']).drop_duplicates('album_name').to_dict('records')
    
    # Memanggil fungsi rekomendasi
    recs = get_recommendations(session['user'])
    
    return render_template('index.html', 
                           albums=albums, 
                           user=session['user'], 
                           recs=recs, 
                           search_query=query, 
                           rated_albums=rated_albums,
                           all_rated=all_rated) # Variabel status rating penuh dikirim ke HTML

# Fungsi untuk menyimpan atau memperbarui rating album dari user ke file CSV
@app.route('/rate', methods=['POST'])
def rate():
    if 'user' not in session: return redirect(url_for('login'))
    user = session['user'] 
    album = request.form.get('album_name')
    rating = int(request.form.get('rating'))
    df_r = pd.read_csv(RATING_FILE) if os.path.exists(RATING_FILE) else pd.DataFrame(columns=['user', 'album', 'rating'])
    
    mask = (df_r['user'] == user) & (df_r['album'] == album)
    if mask.any():
        df_r.loc[mask, 'rating'] = rating
    else:
        new_data = pd.DataFrame([{'user': user, 'album': album, 'rating': rating}])
        df_r = pd.concat([df_r, new_data], ignore_index=True)
    
    df_r.to_csv(RATING_FILE, index=False)
    return redirect(url_for('index'))

# Fungsi untuk menghapus rating yang pernah diberikan user
@app.route('/delete_rating', methods=['POST'])
def delete_rating():
    if 'user' not in session: return redirect(url_for('login'))
    user = session.get('user')
    album_to_delete = request.form.get('album_name')
    if os.path.exists(RATING_FILE):
        df_r = pd.read_csv(RATING_FILE)
        df_r = df_r[~((df_r['user'] == user) & (df_r['album'] == album_to_delete))]
        df_r.to_csv(RATING_FILE, index=False)
    return redirect(url_for('history'))

# Fungsi untuk menampilkan daftar riwayat rating milik user yang sedang login
@app.route('/history')
def history():
    if 'user' not in session: return redirect(url_for('login'))
    history_data = []
    if os.path.exists(RATING_FILE):
        df_r = pd.read_csv(RATING_FILE)
        if not df_r.empty:
            user_ratings = df_r[df_r['user'] == session['user']]
            df_all = get_full_data().drop_duplicates('album_name')
            # Menggabungkan data rating dengan info album (merge) untuk menampilkan gambar di riwayat
            history_data = user_ratings.merge(df_all, left_on='album', right_on='album_name', how='left').to_dict('records')
    return render_template('history.html', user=session['user'], history=history_data)

# Fungsi dashboard khusus admin untuk melihat statistik aktivitas seluruh user
@app.route('/admin')
def admin_dashboard():
    if 'user' not in session or session['user'] != 'admin':
        return "Akses Ditolak. Username Anda harus 'admin'."
    if os.path.exists(RATING_FILE):
        df_r = pd.read_csv(RATING_FILE)
        if not df_r.empty:
            # Agregasi data: menghitung jumlah rating dan rata-rata rating per user
            user_stats = df_r.groupby('user').agg({'album': 'count', 'rating': 'mean'}).reset_index()
            user_stats.columns = ['username', 'total_ratings', 'avg_rating']
            return render_template('admin.html', users=user_stats.to_dict('records'), recent=df_r.tail(5).to_dict('records'))
    return render_template('admin.html', users=[], recent=[])

# Fungsi untuk menampilkan album dengan rating rata-rata tertinggi dari seluruh komunitas user
@app.route('/top_rated')
def top_rated():
    if 'user' not in session: return redirect(url_for('login'))
    if os.path.exists(RATING_FILE):
        df_r = pd.read_csv(RATING_FILE)
        if not df_r.empty:
            stats = df_r.groupby('album')['rating'].agg(['mean', 'count']).reset_index()
            stats = stats.sort_values(by=['mean', 'count'], ascending=False)
            df_all = get_full_data().drop_duplicates('album_name')
            top_data = stats.merge(df_all, left_on='album', right_on='album_name', how='left')
            return render_template('top_rated.html', user=session['user'], albums=top_data.head(10).to_dict('records'))
    return render_template('top_rated.html', user=session['user'], albums=[])

# Fungsi untuk melihat detail album beserta daftar lagu (tracklist) di dalamnya
@app.route('/album/<name>')
def album_detail(name):
    df = get_full_data()
    # Mengambil semua lagu yang termasuk dalam album yang dipilih
    songs = df[df['album_name'] == name].sort_values(by='play_count', ascending=False).to_dict('records')
    album_info = songs[0] if songs else {}
    return render_template('detail.html', songs=songs, album=album_info)

# Fungsi untuk menghapus session data dan keluar dari aplikasi
@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('login'))

# Menjalankan aplikasi Flask dalam mode debug
if __name__ == '__main__':
    app.run(debug=True)