import os
import math
import re
from flask import Flask, render_template, request, jsonify
from flask_cors import CORS
import mysql.connector
from mysql.connector import Error

app = Flask(__name__)
CORS(app)

# MySQL Database Configuration
DB_CONFIG = {
    'host': 'localhost',
    'user': 'root',
    'password': '',
    'database': 'calculator_db',
    'port': 3306
}

# Fallback In-Memory Storage if MySQL is unavailable
in_memory_history = []

def get_db_connection():
    """Establishes and returns MySQL database connection if available."""
    try:
        conn = mysql.connector.connect(**DB_CONFIG)
        return conn
    except Error as e:
        return None

def init_db():
    """Ensures database and history table exist upon startup if MySQL is active."""
    try:
        # First connect without specifying database to create database if missing
        conn = mysql.connector.connect(
            host=DB_CONFIG['host'],
            user=DB_CONFIG['user'],
            password=DB_CONFIG['password'],
            port=DB_CONFIG['port']
        )
        cursor = conn.cursor()
        cursor.execute(f"CREATE DATABASE IF NOT EXISTS {DB_CONFIG['database']}")
        cursor.close()
        conn.close()

        # Connect to specific database and create table
        conn = get_db_connection()
        if conn:
            cursor = conn.cursor()
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS history (
                    id INT AUTO_INCREMENT PRIMARY KEY,
                    expression VARCHAR(255) NOT NULL,
                    result VARCHAR(255) NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            conn.commit()
            cursor.close()
            conn.close()
            print("MySQL Database & Table Initialized Successfully!")
    except Error as e:
        print(f"Notice: MySQL DB Initialization Skipped ({e}). Using In-Memory History Storage.")

# Call DB initialization on launch
init_db()


def safe_evaluate_math(expression: str, deg_mode: bool = True):
    """
    Safely parses and evaluates mathematical expressions including scientific operations.
    """
    try:
        # Pre-process symbols and operators
        expr = expression.replace('×', '*').replace('÷', '/').replace('π', 'math.pi').replace('e', 'math.e')
        
        # Replace exponents
        expr = expr.replace('^', '**')

        # Replace Factorials (e.g. fact(5) -> math.factorial(5))
        expr = re.sub(r'fact\(([^)]+)\)', r'math.factorial(int(\1))', expr)
        expr = re.sub(r'factorial\(([^)]+)\)', r'math.factorial(int(\1))', expr)

        # Handle Trigonometric functions with DEG vs RAD mode
        if deg_mode:
            expr = re.sub(r'\bsin\(([^)]+)\)', r'math.sin(math.radians(\1))', expr)
            expr = re.sub(r'\bcos\(([^)]+)\)', r'math.cos(math.radians(\1))', expr)
            expr = re.sub(r'\btan\(([^)]+)\)', r'math.tan(math.radians(\1))', expr)
            expr = re.sub(r'\basin\(([^)]+)\)', r'math.degrees(math.asin(\1))', expr)
            expr = re.sub(r'\bacos\(([^)]+)\)', r'math.degrees(math.acos(\1))', expr)
            expr = re.sub(r'\batan\(([^)]+)\)', r'math.degrees(math.atan(\1))', expr)
        else:
            expr = re.sub(r'\bsin\(', 'math.sin(', expr)
            expr = re.sub(r'\bcos\(', 'math.cos(', expr)
            expr = re.sub(r'\btan\(', 'math.tan(', expr)
            expr = re.sub(r'\basin\(', 'math.asin(', expr)
            expr = re.sub(r'\bacos\(', 'math.acos(', expr)
            expr = re.sub(r'\batan\(', 'math.atan(', expr)

        # Handle Logarithmic and Square root functions
        expr = re.sub(r'\blog\(([^)]+)\)', r'math.log10(\1)', expr)
        expr = re.sub(r'\bln\(([^)]+)\)', r'math.log(\1)', expr)
        expr = re.sub(r'\bsqrt\(([^)]+)\)', r'math.sqrt(\1)', expr)

        # Whitelist namespace for safe eval
        allowed_names = {
            'math': math,
            'abs': abs,
            'round': round,
            'pow': pow,
            'int': int,
            'float': float
        }

        # Evaluate safely
        res = eval(expr, {"__builtins__": None}, allowed_names)

        # Format result integer/float clean output
        if isinstance(res, float):
            if res.is_integer():
                res = int(res)
            else:
                res = round(res, 8)

        return True, str(res)
    except Exception as err:
        return False, str(err)


@app.route('/')
def home():
    """Serves the single-page frontend."""
    return render_template('index.html')


@app.route('/api/calculate', methods=['POST'])
def calculate():
    """Calculates mathematical expression and stores entry in MySQL history DB."""
    data = request.get_json() or {}
    raw_expression = data.get('expression', '')
    deg_mode = data.get('deg_mode', True)

    if not raw_expression:
        return jsonify({'status': 'error', 'message': 'Expression cannot be empty'}), 400

    success, result_val = safe_evaluate_math(raw_expression, deg_mode)

    if not success:
        return jsonify({'status': 'error', 'message': f'Calculation Error: {result_val}'}), 400

    # Persist in MySQL or fallback in-memory list
    conn = get_db_connection()
    if conn:
        try:
            cursor = conn.cursor()
            cursor.execute(
                "INSERT INTO history (expression, result) VALUES (%s, %s)",
                (raw_expression, str(result_val))
            )
            conn.commit()
            cursor.close()
            conn.close()
        except Error as e:
            print("MySQL Save Error:", e)
            in_memory_history.insert(0, {'expression': raw_expression, 'result': str(result_val)})
    else:
        in_memory_history.insert(0, {'expression': raw_expression, 'result': str(result_val)})

    return jsonify({
        'status': 'success',
        'expression': raw_expression,
        'result': result_val
    })


@app.route('/api/history', methods=['GET'])
def get_history():
    """Retrieves previous calculations from MySQL database or fallback memory."""
    conn = get_db_connection()
    history = []

    if conn:
        try:
            cursor = conn.cursor(dictionary=True)
            cursor.execute("SELECT id, expression, result, created_at FROM history ORDER BY id DESC LIMIT 50")
            history = cursor.fetchall()
            cursor.close()
            conn.close()
            # Convert timestamp to string if present
            for row in history:
                if 'created_at' in row and row['created_at']:
                    row['created_at'] = str(row['created_at'])
            return jsonify({'status': 'success', 'source': 'mysql', 'history': history})
        except Error as e:
            print("MySQL History Fetch Error:", e)

    # Return fallback memory history
    return jsonify({'status': 'success', 'source': 'in_memory', 'history': in_memory_history})


@app.route('/api/history', methods=['DELETE'])
def clear_history():
    """Clears history from MySQL database and in-memory list."""
    global in_memory_history
    in_memory_history = []

    conn = get_db_connection()
    if conn:
        try:
            cursor = conn.cursor()
            cursor.execute("TRUNCATE TABLE history")
            conn.commit()
            cursor.close()
            conn.close()
        except Error as e:
            print("MySQL Clear History Error:", e)

    return jsonify({'status': 'success', 'message': 'History cleared successfully'})


if __name__ == '__main__':
    print("Starting Scientific Calculator Flask App on http://127.0.0.1:5005 ...")
    app.run(debug=True, host='0.0.0.0', port=5005)
