import React, { useState, useEffect } from 'react';
import {
  Card, Form, InputNumber, Select, Checkbox, Button, Row, Col, Statistic, Alert, Table, Divider, Space, message,
} from 'antd';
import { calculateFireWetted, getEnvFactors, getValvesSafe, downloadGeometry3D, extractApiError } from '../api';

function FireWettedForm() {
  const [form] = Form.useForm();
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState(null);
  const [envFactors, setEnvFactors] = useState({});
  const [valves, setValves] = useState([]);

  const valveColumns = [
    { title: 'Manufacturer', dataIndex: 'manufacturer', key: 'manufacturer' },
    { title: 'Series', dataIndex: 'series', key: 'series' },
    { title: 'Model', dataIndex: 'model_code', key: 'model_code' },
    { title: 'Area (mm²)', dataIndex: 'actual_area_mm2', key: 'actual_area_mm2' },
  ];

  useEffect(() => {
    getEnvFactors().then(setEnvFactors).catch(() => {});
  }, []);

  const onFinish = async (values) => {
    setLoading(true);
    try {
      const fFactorNum = typeof values.f_factor === 'string'
        ? (envFactors[values.f_factor] ?? 1.0)
        : Number(values.f_factor ?? 1.0);
      const res = await calculateFireWetted({
        a_wetted_sqft: values.a_wetted_sqft,
        f_factor: fFactorNum,
        heat_of_vap_btu_lb: values.heat_of_vap_btu_lb,
        p1_psia: values.p1_psia,
        p2_psia: values.p2_psia ?? 14.6959,
        t_rankine: values.t_rankine,
        z: values.z || 0.9,
        mw: values.mw,
        k: values.k || 1.3,
        adequate_drainage: Boolean(values.adequate_drainage),
      });
      setResult(res);
      const v = await getValvesSafe(res.Selected_Orifice_Letter);
      setValves(v.valves || []);
      message.success('Calculation completed');
    } catch (err) {
      message.error(extractApiError(err, 'Calculation failed'));
    } finally {
      setLoading(false);
    }
  };

  return (
    <Row gutter={24}>
      <Col span={10}>
        <Card title="Fire Wetted Relief - Input" variant="outlined">
          <Form form={form} layout="vertical" onFinish={onFinish}
            initialValues={{
              a_wetted_sqft: 500, f_factor: 'Bare vessel (no insulation)',
              heat_of_vap_btu_lb: 150, p1_psia: 100, p2_psia: 14.7,
              t_rankine: 600, z: 0.9, mw: 28, k: 1.3, adequate_drainage: false,
            }}>
            <Form.Item name="a_wetted_sqft" label="Wetted Area (sqft)" rules={[{ required: true }]}>
              <InputNumber min={1} style={{ width: '100%' }} />
            </Form.Item>
            <Form.Item name="f_factor" label="Environment Factor (F)">
              <Select>
                {Object.entries(envFactors)
                  .filter(([, val]) => val > 0)
                  .map(([key, val]) => (
                    <Select.Option key={key} value={key}>{key} ({val})</Select.Option>
                  ))}
              </Select>
            </Form.Item>
            <Form.Item name="heat_of_vap_btu_lb" label="Latent Heat (Btu/lb)" rules={[{ required: true }]}>
              <InputNumber min={1} style={{ width: '100%' }} />
            </Form.Item>
            <Row gutter={12}>
              <Col span={12}>
                <Form.Item name="p1_psia" label="P1 (psia)" rules={[{ required: true }]}>
                  <InputNumber min={1} style={{ width: '100%' }} />
                </Form.Item>
              </Col>
              <Col span={12}>
                <Form.Item name="p2_psia" label="Back Pressure P2 (psia)">
                  <InputNumber min={0} style={{ width: '100%' }} />
                </Form.Item>
              </Col>
            </Row>
            <Form.Item name="t_rankine" label="Gas Temp (°R)" rules={[{ required: true }]}>
              <InputNumber min={100} style={{ width: '100%' }} />
            </Form.Item>
            <Row gutter={12}>
              <Col span={8}>
                <Form.Item name="z" label="Z">
                  <InputNumber min={0.1} max={2.0} step={0.05} style={{ width: '100%' }} />
                </Form.Item>
              </Col>
              <Col span={8}>
                <Form.Item name="mw" label="MW" rules={[{ required: true }]}>
                  <InputNumber min={1} style={{ width: '100%' }} />
                </Form.Item>
              </Col>
              <Col span={8}>
                <Form.Item name="k" label="k">
                  <InputNumber min={1.01} max={2.5} step={0.05} style={{ width: '100%' }} />
                </Form.Item>
              </Col>
            </Row>
            <Form.Item name="adequate_drainage" valuePropName="checked">
              <Checkbox>Adequate Drainage &amp; Firefighting (API 521 C = 21,000)</Checkbox>
            </Form.Item>
            <Button type="primary" htmlType="submit" loading={loading} block size="large" danger>
              CALCULATE FIRE CASE
            </Button>
          </Form>
        </Card>
      </Col>
      <Col span={14}>
        {result && (
          <>
            <Card title="Results" variant="outlined" extra={
              result.Selected_Orifice_Letter && result.Selected_Orifice_Letter.length <= 2 ? (
                <Space>
                  <Button size="small" onClick={() => downloadGeometry3D(result.Selected_Orifice_Letter, 'conventional', 'stl')}>3D STL</Button>
                  <Button size="small" onClick={() => downloadGeometry3D(result.Selected_Orifice_Letter, 'conventional', 'obj')}>3D OBJ</Button>
                </Space>
              ) : null
            }>
              {String(result.Selected_Orifice_Letter || '').includes('Multiple') && (
                <Alert message="Exceeds API 526 Orifice T — increase Parallel Valves." type="warning" showIcon style={{ marginBottom: 12 }} />
              )}
              <Row gutter={16}>
                <Col span={6}>
                  <Statistic title="Heat Absorption" value={result.Heat_Absorption_Btu_h} precision={0} suffix="Btu/h" />
                </Col>
                <Col span={6}>
                  <Statistic title="Relief Load" value={result.Relief_Load_lb_h} precision={0} suffix="lb/h" />
                </Col>
                <Col span={6}>
                  <Statistic title="Required Area" value={result.Required_Area_sqin} precision={4} suffix="sq.in" />
                </Col>
                <Col span={6}>
                  <Statistic title="Selected Orifice" value={result.Selected_Orifice_Letter}
                    suffix={`(${result.Selected_Orifice_Area_sqin} sq.in)`} valueStyle={{ color: '#cf1322' }} />
                </Col>
              </Row>
            </Card>
            <Divider />
            <Card title={`Vendor Valves (${valves.length} found)`} variant="outlined">
              <Table dataSource={valves} columns={valveColumns} rowKey={(r, i) => `${r.model_code}-${i}`}
                size="small" pagination={{ pageSize: 5 }} />
            </Card>
          </>
        )}
        {!result && (
          <div className="psv-empty-state">
            <Alert
              message="Awaiting Calculation — API 521 §4.4.13 Fire Wetted Vessel"
              description="Computes fire heat absorption (C = 21,000 with credit or 34,500 without), vapor relief rate, and API 526 orifice size."
              type="warning"
              showIcon
            />
          </div>
        )}
      </Col>
    </Row>
  );
}

export default FireWettedForm;
