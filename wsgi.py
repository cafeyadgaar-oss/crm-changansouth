"""WSGI entry point: `gunicorn wsgi:app` or point PythonAnywhere at this file."""
from crm.app import create_app

app = create_app()

if __name__ == "__main__":
    app.run(debug=True, port=5000)
