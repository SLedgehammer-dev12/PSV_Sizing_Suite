import os
import html
import tempfile
from datetime import datetime, timezone
from PyQt5.QtGui import QDesktopServices, QTextDocument
from PyQt5.QtCore import QUrl
from PyQt5.QtPrintSupport import QPrinter
from core import __version_tag__


def build_report_html(tab_name, inputs_dict, results_dict, unit_system="USC", epc_meta=None):
    safe_tab = html.escape(str(tab_name))
    unit_label = "USC (American)" if unit_system == "USC" else "SI (Metric)"
    generated_utc = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    meta = epc_meta or {}
    doc_no = html.escape(str(meta.get("document_no") or "PSV-CALC-001"))
    job_no = html.escape(str(meta.get("job_no") or "-"))
    tag_no = html.escape(str(meta.get("tag_no") or "-"))
    client = html.escape(str(meta.get("client") or "-"))
    rev = html.escape(str(meta.get("revision") or "0"))
    prepared_by = html.escape(str(meta.get("prepared_by") or "-"))
    checked_by = html.escape(str(meta.get("checked_by") or "-"))
    approved_by = html.escape(str(meta.get("approved_by") or "-"))
    safe_inputs = "".join(
        f"<tr><td>{html.escape(str(k))}</td><td>{html.escape(str(v))}</td></tr>"
        for k, v in inputs_dict.items()
    )
    safe_results = "".join(
        f"<tr><td>{html.escape(str(k))}</td><td class='highlight'>{html.escape(str(v))}</td></tr>"
        for k, v in results_dict.items()
    )
    return f"""
    <html>
    <head>
        <title>PSV Sizing Report - {safe_tab}</title>
        <style>
            @media print {{ body {{ margin: 20px; }} }}
            body {{ font-family: 'Segoe UI', -apple-system, BlinkMacSystemFont, sans-serif; margin: 36px; color: #0F172A; background: #FFFFFF; font-variant-numeric: tabular-nums; }}
            h1 {{ color: #1E3A5F; border-bottom: 2px solid #1E3A5F; padding-bottom: 10px; margin-bottom: 8px; font-size: 22px; }}
            h2 {{ color: #1E3A5F; margin-top: 26px; font-size: 16px; border-left: 3px solid #1E3A5F; padding-left: 10px; }}
            .meta {{ color: #475569; font-size: 13px; margin: 4px 0; }}
            table {{ border-collapse: collapse; width: 100%; margin-top: 12px; font-size: 13px; }}
            th, td {{ border: 1px solid #E2E8F0; padding: 10px 12px; text-align: left; }}
            th {{ background-color: #F8FAFC; color: #0F172A; font-weight: 600; width: 48%; }}
            .epc-table th {{ width: auto; }}
            .assumptions {{ font-size: 13px; color: #334155; padding-left: 18px; line-height: 1.6; }}
            .footer {{ margin-top: 40px; font-size: 12px; color: #475569; border-top: 1px solid #E2E8F0; padding-top: 12px; }}
            .highlight {{ color: #059669; font-weight: 700; }}
        </style>
    </head>
    <body>
        <h1>Pressure Safety Valve (PSV) Sizing Datasheet</h1>
        <p class='meta'><strong>Calculation Scenario:</strong> {safe_tab} &nbsp;|&nbsp; <strong>Generated:</strong> {generated_utc}</p>
        <p class='meta'><strong>Reference Standards:</strong> API Standard 520 (Part I 10th Ed. &amp; Part II 7th Ed.), API Standard 521 (7th Ed.), API Standard 526</p>

        <table class='epc-table'>
            <tr><th>Document No.</th><td>{doc_no}</td><th>Job / Project</th><td>{job_no}</td><th>Rev</th><td>{rev}</td></tr>
            <tr><th>Client</th><td>{client}</td><th>PSV Tag / Item</th><td>{tag_no}</td><th>Unit System</th><td>{unit_label}</td></tr>
        </table>

        <h2>1. Input Parameters</h2>
        <table>
            <tr><th>Parameter</th><th>Value</th></tr>
            {safe_inputs}
        </table>

        <h2>2. Calculation Results</h2>
        <table>
            <tr><th>Result Parameter</th><th>Value</th></tr>
            {safe_results}
        </table>

        <h2>3. Standards &amp; Methods</h2>
        <table>
            <tr><th>Item</th><th>Reference</th></tr>
            <tr><td>Liquid relief sizing</td><td>API 520 Part I §5.8 (Q = 38·Kd·Kw·Kc·Kv·A·√(ΔP/G))</td></tr>
            <tr><td>Viscosity correction (Kv)</td><td>API 520 Part I 10th ed. Eq.34: Kv = (1 + 170/Re)^-0.5, Re &gt;= 80; Kv = 1.0 for mu &lt;= 100 cP (5.8.1.3)</td></tr>
            <tr><td>Gas/vapor sizing</td><td>API 520 Part I §5.6 (critical: C=520·√(k·(2/(k+1))^((k+1)/(k-1))))</td></tr>
            <tr><td>Two-phase (Omega method)</td><td>API 520 Part I Annex C (ηc, G, A = W/(25·G·Kd·Kb·Kc))</td></tr>
            <tr><td>Fire wetted relief load</td><td>API 521 §4.4.13 (Q = 21000·F·A^0.82 or 34500 without credit)</td></tr>
            <tr><td>Fire unwetted area</td><td>API 521 §4.4.13.2.4 Eq. 9-11 (A = F'·A'/(C(k)·√P1), F' &gt;= 0.01 USC floor)</td></tr>
            <tr><td>Thermal expansion load</td><td>API 521 §4.4.12 (Q = β·H/(500·G·Cp))</td></tr>
            <tr><td>Effective discharge coefficient (Kd)</td><td>API 520 Part I Table 1 (0.975 gas, 0.65 liquid)</td></tr>
            <tr><td>Orifice areas</td><td>API 526 (D = 0.110 ... T = 26.0 sq.in)</td></tr>
        </table>

        <h2>4. Engineering Assumptions &amp; Design Basis</h2>
        <ul class='assumptions'>
            <li>Protected equipment is designed and built to ASME Boiler &amp; Pressure Vessel Code Section VIII.</li>
            <li>Sizing follows API Standard 520 Part I (10th Ed.) and API Standard 521 (7th Ed.) using effective areas and preliminary/certified Kd.</li>
            <li>Rated Flow reflects actual orifice capacity (A_sel / A_req) and should be used to verify inlet (&le; 3% set) and discharge/flare header piping.</li>
        </ul>

        <h2>5. Revision &amp; Approval Sign-Off</h2>
        <table class='epc-table'>
            <tr><th>Rev</th><th>Role</th><th>Name</th><th>Date (UTC)</th><th>Signature</th></tr>
            <tr><td>{rev}</td><td>Prepared By</td><td>{prepared_by}</td><td>{generated_utc}</td><td></td></tr>
            <tr><td>{rev}</td><td>Checked By</td><td>{checked_by}</td><td></td><td></td></tr>
            <tr><td>{rev}</td><td>Approved Process</td><td>{approved_by}</td><td></td><td></td></tr>
        </table>

        <div class="footer">
            Generated by PSV Sizing Suite {__version_tag__} <br>
            Unit System: {unit_label}<br>
            Note: Preliminary engineering datasheet. Final PRD selection requires certified vendor capacity verification.
        </div>
    </body>
    </html>
    """


def export_report_pdf(tab_name, inputs_dict, results_dict, output_path, unit_system="USC", epc_meta=None):
    html_content = build_report_html(tab_name, inputs_dict, results_dict, unit_system, epc_meta=epc_meta)
    printer = QPrinter(QPrinter.HighResolution)
    printer.setOutputFormat(QPrinter.PdfFormat)
    printer.setOutputFileName(output_path)
    doc = QTextDocument()
    doc.setHtml(html_content)
    doc.print_(printer)
    return output_path


def generate_and_open_report(tab_name, inputs_dict, results_dict, unit_system="USC", output_path=None, epc_meta=None):
    html_content = build_report_html(tab_name, inputs_dict, results_dict, unit_system, epc_meta=epc_meta)
    if output_path:
        report_path = output_path
        with open(report_path, "w", encoding="utf-8") as f:
            f.write(html_content)
    else:
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".html", prefix="PSV_Sizing_Report_",
            delete=False, encoding="utf-8",
        ) as f:
            report_path = f.name
            f.write(html_content)

    QDesktopServices.openUrl(QUrl.fromLocalFile(report_path))
    return report_path
