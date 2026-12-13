from flask import flash, render_template, request, Response, jsonify
from flask import redirect, url_for
from urllib.parse import urlsplit
from flask_login import current_user, login_user, logout_user, login_required
import sqlalchemy as sa
from app import app, db 
from app.models import User
from app.forms import LoginForm, RegistrationForm, EditProfileForm
from app.forms import EmptyForm, TripForm, ResetPasswordRequestForm, ResetPasswordForm
from app.models import Trip
from datetime import datetime, timezone

global frame_queue
global servo_queue
global ranger_queue
global stop_event


@app.before_request
def before_request():
    if current_user.is_authenticated:
        current_user.last_seen = datetime.now(timezone.utc)
        db.session.commit() 


@app.route('/', methods=['GET', 'POST'])
@app.route('/index', methods=['GET', 'POST'])
@login_required
def index():
    form = TripForm()
    if form.validate_on_submit():
        trip = Trip(comment=form.trip.data, driver=current_user)
        db.session.add(trip)
        db.session.commit()
        flash('Your trip is now live!')
        return redirect(url_for('index'))

    page = request.args.get('page', 1, type=int)
    trips = db.paginate(current_user.following_trips(), page=page,
                        per_page=app.config['TRIPS_PER_PAGE'], error_out=False)

    next_url = url_for('index', page=trips.next_num) \
        if trips.has_next else None
    prev_url = url_for('index', page=trips.prev_num) \
        if trips.has_prev else None
    return render_template('index.html', title='Home', form=form,
                           trips=trips.items, next_url=next_url,
                           prev_url=prev_url)

    
@app.route('/profile')
def profile():
    return render_template('profile.html')  



@app.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        return redirect(url_for('index'))

    form = LoginForm()
    if form.validate_on_submit():

        user = db.session.scalar(
            sa.select(User).where(User.username == form.username.data))
        if user is None or not user.check_password(form.password.data):
            flash('Invalid username or password')
            return redirect(url_for('login'))
        login_user(user, remember=form.remember_me.data)

        next_page = request.args.get('next')
        if not next_page or urlsplit(next_page).netloc != '':
            next_page = url_for('index')
        return redirect(next_page)
    return render_template('login.html', title='Sign In', form=form)



@app.route('/logout')
def logout():
    logout_user()
    return redirect(url_for('index'))



@app.route('/register', methods=['GET', 'POST'])
def register():
    if current_user.is_authenticated:
        return redirect(url_for('index'))
    form = RegistrationForm()
    if form.validate_on_submit():
        user = User(username=form.username.data, email=form.email.data)
        user.set_password(form.password.data)
        db.session.add(user)
        db.session.commit()
        flash('Congratulations, you are now a registered user!')
        return redirect(url_for('login'))
    return render_template('register.html', title='Register', form=form)


@app.route('/reset_password_request', methods=['GET', 'POST'])
def reset_password_request():
    if current_user.is_authenticated:
        return redirect(url_for('index'))
    form = ResetPasswordRequestForm()
    if form.validate_on_submit():
        user = db.session.scalar(
            sa.select(User).where(User.email == form.email.data))
        if user:
            send_password_reset_email(user)
        flash('Check your email for the instructions to reset your password')
        return redirect(url_for('login'))
    return render_template('reset_password_request.html',
                           title='Reset Password', form=form)


@app.route('/reset_password/<token>', methods=['GET', 'POST'])
def reset_password(token):
    if current_user.is_authenticated:
        return redirect(url_for('index'))
    user = User.verify_reset_password_token(token)
    if not user:
        return redirect(url_for('index'))
    form = ResetPasswordForm()
    if form.validate_on_submit():
        user.set_password(form.password.data)
        db.session.commit()
        flash('Your password has been reset.')
        return redirect(url_for('login'))
    return render_template('reset_password.html', form=form)



@app.route('/user/<username>')
@login_required
def user(username):
    user = db.first_or_404(sa.select(User).where(User.username == username))
    page = request.args.get('page', 1, type=int)
    query = user.trips.select().order_by(Trip.timestamp.desc())
    trips = db.paginate(query, page=page,
                        per_page=app.config['TRIPS_PER_PAGE'],
                        error_out=False)
    next_url = url_for('user', username=user.username, page=trips.next_num) \
        if trips.has_next else None
    prev_url = url_for('user', username=user.username, page=trips.prev_num) \
        if trips.has_prev else None
    form = EmptyForm()
    return render_template('user.html', user=user, trips=trips.items,
                           next_url=next_url, prev_url=prev_url, form=form)


@app.route('/edit_profile', methods=['GET', 'POST'])
@login_required
def edit_profile():
    form = EditProfileForm(current_user.username)
    if form.validate_on_submit():
        current_user.username = form.username.data
        current_user.about_me = form.about_me.data
        db.session.commit()
        flash('Your changes have been saved.')
        return redirect(url_for('edit_profile'))
    elif request.method == 'GET':
        form.username.data = current_user.username
        form.about_me.data = current_user.about_me
    return render_template('edit_profile.html', title='Edit Profile', form=form)


@app.route('/follow/<username>', methods=['POST'])
@login_required
def follow(username):
    form = EmptyForm()
    if form.validate_on_submit():
        user = db.session.scalar(
            sa.select(User).where(User.username == username))
        if user is None:
            flash(f'User {username} not found.')
            return redirect(url_for('index'))
        if user == current_user:
            flash('You cannot follow yourself!')
            return redirect(url_for('user', username=username))
        current_user.follow(user)
        db.session.commit()
        flash(f'You are following {username}!')
        return redirect(url_for('user', username=username))
    else:
        return redirect(url_for('index'))


@app.route('/unfollow/<username>', methods=['POST'])
@login_required
def unfollow(username):
    form = EmptyForm()
    if form.validate_on_submit():
        user = db.session.scalar(
            sa.select(User).where(User.username == username))
        if user is None:
            flash(f'User {username} not found.')
            return redirect(url_for('index'))
        if user == current_user:
            flash('You cannot unfollow yourself!')
            return redirect(url_for('user', username=username))
        current_user.unfollow(user)
        db.session.commit()
        flash(f'You are not following {username}.')
        return redirect(url_for('user', username=username))
    else:
        return redirect(url_for('index'))


@app.route('/explore')
@login_required
def explore():
    page = request.args.get('page', 1, type=int)
    query = sa.select(Trip).order_by(Trip.timestamp.desc())
    trips = db.paginate(query, page=page, per_page=app.config['TRIPS_PER_PAGE'], error_out=False)
    next_url = url_for('explore', page=trips.next_num) \
        if trips.has_next else None
    prev_url = url_for('explore', page=trips.prev_num) \
        if trips.has_prev else None
    return render_template("index.html", title='Explore', trips=trips.items,
                           next_url=next_url, prev_url=prev_url)



def generate_mjpeg(frame_queue):
    while True:
        frame_bytes = frame_queue.get()
        yield(b'--frame\r\n'
               b'Content-Type: image/jpeg\r\n\r\n' + frame_bytes + b'\r\n')

@app.route('/stream_mjpeg')
def stream_mjpeg():
    return Response(generate_mjpeg(frame_queue),
                    mimetype='multipart/x-mixed-replace; boundary=frame')


@app.route('/servo/<servoname>', methods=['POST'])
def set_servo(servoname):
    data = request.get_json()
    angle = data.get('angle', 0)
    
    q = servo_queue
    # Flush older unexecuted commands so the servo moves to the most recent slider position
    while not q.empty():
        try:
            q.get_nowait()
        except mp.queues.Empty:
            break
            
    q.put(angle)
    return jsonify({"status": "ok", "angle": angle})
