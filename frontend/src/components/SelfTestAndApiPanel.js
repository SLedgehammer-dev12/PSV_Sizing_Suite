import React, { useEffect, useState } from 'react';
import { Card, Button, Table, Tag, Space, Alert, Divider, message } from 'antd';
import { API_BASE, getSelfTest, extractApiError } from '../api';

function SelfTestAndApiPanel() {
  const [loading, setLoading] = useState(false);
  const [report, setReport] = useState(null);

  const runSelfTest = async () => {
    setLoading(true);
    try {
      const data = await getSelfTest();
      setReport(data);
    } catch (err) {
      message.error(extractApiError(err, 'Self-test endpoint unreachable'));
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    runSelfTest();
  }, []);

  const columns = [
    { title: 'ID', dataIndex: 'id', key: 'id', width: 80 },
    { title: 'Benchmark Case', dataIndex: 'name', key: 'name' },
    { title: 'Standard Reference', dataIndex: 'standard_ref', key: 'standard_ref' },
    { title: 'Expected', key: 'expected', render: (_, r) => `${r.expected} ${r.unit}` },
    { title: 'Computed', key: 'computed', render: (_, r) => `${r.computed} ${r.unit}` },
    { title: 'Error %', dataIndex: 'rel_error_pct', key: 'rel_error_pct', render: (v) => `${Number(v).toFixed(4)}%` },
    {
      title: 'Status',
      dataIndex: 'passed',
      key: 'passed',
      render: (ok) => <Tag color={ok ? 'green' : 'red'}>{ok ? 'PASS' : 'FAIL'}</Tag>,
    },
  ];

  return (
    <>
      <Card
        title="Automated IQ/OQ Verification & API Reference"
        extra={
          <Space>
            <Button type="primary" onClick={runSelfTest} loading={loading}>
              Run Self-Test
            </Button>
            <Button href={`${API_BASE}/docs`} target="_blank" rel="noopener noreferrer">Swagger Docs</Button>
            <Button href={`${API_BASE}/redoc`} target="_blank" rel="noopener noreferrer">ReDoc</Button>
          </Space>
        }
      >
        {report ? (
          <>
            <Alert
              type={report.all_passed ? 'success' : 'error'}
              showIcon
              message={`API 520 / API 521 Benchmark Suite: ${report.passed}/${report.total} Passed`}
              description={`Timestamp (UTC): ${report.timestamp}`}
              style={{ marginBottom: 16 }}
            />
            <Table
              dataSource={report.cases || []}
              columns={columns}
              rowKey="id"
              size="small"
              pagination={false}
            />
          </>
        ) : (
          <Alert type="info" showIcon message="Loading API 520/521 self-test status..." />
        )}
      </Card>
      <Divider />
      <Card title="Key REST Endpoints" size="small">
        <ul>
          <li><code>POST /api/v1/size</code> — Unified ReliefCase sizing with full provenance</li>
          <li><code>POST /api/v1/direct-integration</code> — API 520 Annex B isentropic real-gas integration</li>
          <li><code>POST /api/v1/two-phase-flash</code> — CoolProp EOS two-phase Omega flash</li>
          <li><code>POST /api/v1/piping/compressible</code> — API 520 Part II Fanno pipe drop &amp; 3% inlet check</li>
          <li><code>GET /api/v1/geometry/3d/&lt;orifice&gt;?format=json|stl|obj</code> — Parametric 3D PSV mesh &amp; CAD export</li>
          <li><code>GET /api/v1/projects</code> / <code>POST /api/v1/projects</code> — SQLite project &amp; PSV tag persistence</li>
          <li><code>GET /api/v1/self-test</code> — Deterministic 14-case API 520/521 verification</li>
        </ul>
      </Card>
    </>
  );
}

export default SelfTestAndApiPanel;
