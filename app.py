
from flask import Flask, request, render_template_string
from werkzeug.utils import secure_filename
from invoice_processor import extract_invoice, flag_anomalies
from pathlib import Path
import tempfile

app = Flask(__name__)

PAGE = """
<!DOCTYPE html>
<html>
<head>
    <title>Invoice Processing System</title>
    <style>
        body { font-family: Arial; background: #eef2f7; padding: 30px; }
        .container { max-width: 950px; margin: auto; background: white;
                     padding: 25px; border-radius: 12px; }
        h1 { color: #173b67; }
        button { background: #1769aa; color: white; padding: 12px 20px;
                 border: 0; border-radius: 6px; cursor: pointer; }
        table { width: 100%; border-collapse: collapse; margin-top: 20px; }
        th, td { padding: 10px; border: 1px solid #ddd; text-align: left; }
        th { background: #173b67; color: white; }
        .error { color: #b00020; }
    </style>
</head>
<body>
<div class="container">
    <h1>Automated Invoice Processing</h1>
    <p>Upload invoice PDF or TXT files to extract details and detect anomalies.</p>

    <form method="POST" enctype="multipart/form-data">
        <input type="file" name="files" multiple required>
        <br><br>
        <button type="submit">Process Invoices</button>
    </form>

    {% for error in errors %}
        <p class="error">{{ error }}</p>
    {% endfor %}

    {% if records %}
    <h2>Invoice Results</h2>
    <table>
        <tr>
            <th>Vendor</th><th>Invoice No.</th><th>Date</th>
            <th>Currency</th><th>Total</th><th>Anomalies</th>
        </tr>
        {% for r in records %}
        <tr>
            <td>{{ r.vendor_name or "-" }}</td>
            <td>{{ r.invoice_number or "-" }}</td>
            <td>{{ r.invoice_date or "-" }}</td>
            <td>{{ r.currency or "-" }}</td>
            <td>{{ r.total if r.total is not none else "-" }}</td>
            <td>{{ r.anomaly_flags | join(", ") or "None" }}</td>
        </tr>
        {% endfor %}
    </table>
    {% endif %}
</div>
</body>
</html>
"""

@app.route("/", methods=["GET", "POST"])
def home():
    records = []
    errors = []

    if request.method == "POST":
        files = request.files.getlist("files")

        with tempfile.TemporaryDirectory() as temp:
            for index, file in enumerate(files):
                if not file or not file.filename:
                    continue

                filename = secure_filename(file.filename)
                if Path(filename).suffix.lower() not in {".pdf", ".txt"}:
                    errors.append(f"{filename}: Only PDF and TXT files are supported.")
                    continue

                path = Path(temp) / f"{index}_{filename}"
                file.save(path)

                try:
                    records.append(extract_invoice(path))
                except Exception as exc:
                    errors.append(f"{filename}: {exc}")

            if records:
                flag_anomalies(records)

    return render_template_string(
        PAGE, records=records, errors=errors
    )

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)
