import React, { useState } from 'react';
import {
  Card, Form, InputNumber, Select, Button, Row, Col, Statistic,
  Table, Alert, Divider, Space, message,
} from 'antd';
import { calculateThermalExpansion, getValvesSafe, downloadGeometry3D, extractApiError } from '../api';

function ThermalExpansionForm() {
  const [form] = Form.useForm();
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState(null);
  const [valves, setValves] = useState([]);
  const [valveType, setValveType] = useState('conventional');

  const valveColumns = [
    { title: 'Manufacturer', dataIndex: 'manufacturer', key: 'manufacturer' },
    { title: 'Series', dataIndex: 'series', key: 'series' },
    { title: 'Model', dataIndex: 'model_code', key: 'model_code' },
    { title: 'Design', dataIndex: 'design_type', key: 'design_type' },
    { title: 'Area (mm²)', dataIndex: 'actual_area_mm2', key: 'actual_area_mm2' },
  ];

  const onFinish = async (values) => {
    setLoading(true);
    try {
      const vt = values.valve_type || 'conventional';
      setValveType(vt);
      const res = await calculateThermalExpansion({
        b_expansion_coeff: values.b_expansion_coeff,
        h_heat_transfer_btu_h: values.h_heat_transfer_btu_h,
        g_specific_gravity: values.g_specific_gravity,
        c_specific_heat: values.c_specific_heat,
        mu_cp: values.mu_cp || 1.0,
        p1_psia: values.p1_psia,
        p2_psia: values.p2_psia,
        num_valves: values.num_valves || 1,
        valve_type: vt,
      });
      setResult(res);
      const v = await getValvesSafe(res.Selected_Orifice_Letter, { valve_type: vt, service: 'liquid' });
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
        <Card title="Thermal Expansion Relief - Input" variant="outlined">
          <Form form={form} layout="vertical" onFinish={onFinish}
            initialValues={{
              b_expansion_coeff: 0.0005, h_heat_transfer_btu_h: 50000,
              g_specific_gravity: 0.85, c_specific_heat: 0.5,
              mu_cp: 1.0, p1_psia: 150, p2_psia: 14.7,
              num_valves: 1, valve_type: 'conventional',
            }}>
            <Row gutter={12}>
              <Col span={12}>
                <Form.Item name="b_expansion_coeff" label="Expansion Coeff β (1/°F)" tooltip="Cubic liquid thermal expansion coefficient (hydrocarbons ~ 0.0005 /°F)" rules={[{ required: true }]}>
                  <InputNumber min={0.00001} step={0.0001} style={{ width: '100%' }} />
                </Form.Item>
              </Col>
              <Col span={12}>
                <Form.Item name="h_heat_transfer_btu_h" label="Heat Input H (Btu/h)" rules={[{ required: true }]}>
                  <InputNumber min={1} style={{ width: '100%' }} />
                </Form.Item>
              </Col>
            </Row>
            <Row gutter={12}>
              <Col span={12}>
                <Form.Item name="g_specific_gravity" label="Specific Gravity (G)" rules={[{ required: true }]}>
                  <InputNumber min={0.01} step={0.05} style={{ width: '100%' }} />
                </Form.Item>
              </Col>
              <Col span={12}>
                <Form.Item name="c_specific_heat" label="Specific Heat Cp (Btu/lb·°F)" rules={[{ required: true }]}>
                  <InputNumber min={0.01} step={0.05} style={{ width: '100%' }} />
                </Form.Item>
              </Col>
            </Row>
            <Row gutter={12}>
              <Col span={12}>
                <Form.Item name="p1_psia" label="Relieving Pressure P1 (psia)" rules={[{ required: true }]}>
                  <InputNumber min={1} style={{ width: '100%' }} />
                </Form.Item>
              </Col>
              <Col span={12}>
                <Form.Item name="p2_psia" label="Back Pressure P2 (psia)" rules={[{ required: true }]}>
                  <InputNumber min={0.1} style={{ width: '100%' }} />
                </Form.Item>
              </Col>
            </Row>
            <Row gutter={12}>
              <Col span={12}>
                <Form.Item name="mu_cp" label="Viscosity (cP)">
                  <InputNumber min={0.01} style={{ width: '100%' }} />
                </Form.Item>
              </Col>
              <Col span={12}>
                <Form.Item name="num_valves" label="Parallel Valves">
                  <InputNumber min={1} max={10} style={{ width: '100%' }} />
                </Form.Item>
              </Col>
            </Row>
            <Form.Item name="valve_type" label="Valve Type">
              <Select>
                <Select.Option value="conventional">Conventional</Select.Option>
                <Select.Option value="balanced_bellows">Balanced Bellows</Select.Option>
                <Select.Option value="pilot">Pilot Operated</Select.Option>
              </Select>
            </Form.Item>
            <Button type="primary" htmlType="submit" loading={loading} block size="large">
              CALCULATE THERMAL RELIEF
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
                  <Button size="small" onClick={() => downloadGeometry3D(result.Selected_Orifice_Letter, valveType, 'stl')}>3D STL</Button>
                  <Button size="small" onClick={() => downloadGeometry3D(result.Selected_Orifice_Letter, valveType, 'obj')}>3D OBJ</Button>
                </Space>
              ) : null
            }>
              {String(result.Selected_Orifice_Letter || '').includes('Multiple') && (
                <Alert message="Exceeds API 526 Orifice T — increase Parallel Valves." type="warning" showIcon style={{ marginBottom: 12 }} />
              )}
              <Row gutter={16}>
                <Col span={8}>
                  <Statistic title="Relief Load" value={result.Relief_Load_gpm} suffix="GPM" precision={4} />
                </Col>
                <Col span={8}>
                  <Statistic title="Required Area" value={result.Required_Area_Final_sqin ?? result.Required_Area_sqin} suffix="sq.in" precision={4} />
                </Col>
                <Col span={8}>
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
              message="Awaiting Calculation — API 521 §4.4.12 Thermal Expansion"
              description="Sizes liquid thermal relief rate Q = beta*H/(500*G*Cp) and selects an API 526 orifice with viscous Kv correction."
              type="info"
              showIcon
            />
          </div>
        )}
      </Col>
    </Row>
  );
}

export default ThermalExpansionForm;
