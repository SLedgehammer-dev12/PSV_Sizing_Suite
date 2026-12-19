import React, { useState } from 'react';
import {
  Card, Form, Input, InputNumber, Select, Button, Row, Col, Statistic,
  Table, Alert, Divider, message, Space,
} from 'antd';
import { calculateGasRelief, calculateDirectIntegration, getValvesSafe, downloadGeometry3D, extractApiError } from '../api';

function GasReliefForm() {
  const [form] = Form.useForm();
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState(null);
  const [valves, setValves] = useState([]);
  const [valveType, setValveType] = useState('conventional');
  const [sizingMethod, setSizingMethod] = useState('gas');

  const onFinish = async (values) => {
    setLoading(true);
    try {
      let res;
      const vt = values.valve_type || 'conventional';
      setValveType(vt);
      if (values.sizing_method === 'annex_b') {
        res = await calculateDirectIntegration({
          fluid: values.fluid || 'Methane',
          w_lb_h: values.w_lb_h,
          p1_psia: values.p1_psia,
          p2_psia: values.p2_psia,
          t1_rankine: values.t_rankine,
          num_valves: values.num_valves || 1,
          eos: values.eos || 'HEOS',
        });
      } else {
        const payload = {
          w_lb_h: values.w_lb_h,
          p1_psia: values.p1_psia,
          p2_psia: values.p2_psia,
          t_rankine: values.t_rankine,
          z: values.z,
          mw: values.mw,
          k: values.k,
          valve_type: vt,
          num_valves: values.num_valves || 1,
        };
        if (values.set_pressure_psig) {
          payload.set_pressure_psig = values.set_pressure_psig;
        }
        res = await calculateGasRelief(payload);
      }
      setResult(res);
      const v = await getValvesSafe(res.Selected_Orifice_Letter, { valve_type: vt });
      setValves(v.valves || []);
      message.success('Calculation completed');
    } catch (err) {
      message.error(extractApiError(err, 'Calculation failed'));
    } finally {
      setLoading(false);
    }
  };

  const valveColumns = [
    { title: 'Manufacturer', dataIndex: 'manufacturer', key: 'manufacturer' },
    { title: 'Series', dataIndex: 'series', key: 'series' },
    { title: 'Model', dataIndex: 'model_code', key: 'model_code' },
    { title: 'Area (mm²)', dataIndex: 'actual_area_mm2', key: 'actual_area_mm2' },
  ];

  return (
    <Row gutter={24}>
      <Col span={10}>
        <Card title="Gas/Vapor Relief - Input" variant="outlined">
          <Form form={form} layout="vertical" onFinish={onFinish}
            initialValues={{
              sizing_method: 'gas', fluid: 'Methane', eos: 'HEOS',
              w_lb_h: 10000, p1_psia: 500, p2_psia: 14.7,
              t_rankine: 600, z: 0.9, mw: 28, k: 1.4, num_valves: 1,
              valve_type: 'conventional',
            }}>
            <Form.Item name="sizing_method" label="Sizing Method">
              <Select onChange={setSizingMethod}>
                <Select.Option value="gas">API 520 Ideal/Real Gas (Eq. 6/16)</Select.Option>
                <Select.Option value="annex_b">API 520 Annex B Direct Integration</Select.Option>
              </Select>
            </Form.Item>
            {sizingMethod === 'annex_b' && (
              <Row gutter={12}>
                <Col span={14}>
                  <Form.Item name="fluid" label="CoolProp Fluid" rules={[{ required: true }]}>
                    <Input placeholder="e.g. Methane, CO2, Nitrogen" />
                  </Form.Item>
                </Col>
                <Col span={10}>
                  <Form.Item name="eos" label="EOS">
                    <Select>
                      <Select.Option value="HEOS">HEOS</Select.Option>
                      <Select.Option value="PR">PR</Select.Option>
                      <Select.Option value="SRK">SRK</Select.Option>
                    </Select>
                  </Form.Item>
                </Col>
              </Row>
            )}
            <Form.Item name="w_lb_h" label="Mass Flow Rate (lb/h)" rules={[{ required: true }]}>
              <InputNumber min={1} style={{ width: '100%' }} />
            </Form.Item>
            <Row gutter={12}>
              <Col span={12}>
                <Form.Item name="p1_psia" label="P1 (psia)" rules={[{ required: true }]}>
                  <InputNumber min={1} style={{ width: '100%' }} />
                </Form.Item>
              </Col>
              <Col span={12}>
                <Form.Item name="p2_psia" label="P2 (psia)" rules={[{ required: true }]}>
                  <InputNumber min={0} style={{ width: '100%' }} />
                </Form.Item>
              </Col>
            </Row>
            <Form.Item name="t_rankine" label="Temperature (°R)" rules={[{ required: true }]}>
              <InputNumber min={100} style={{ width: '100%' }} />
            </Form.Item>
            <Row gutter={12}>
              <Col span={8}>
                <Form.Item name="z" label="Z" tooltip="Compressibility factor at relieving P1, T1" rules={[{ required: sizingMethod !== 'annex_b' }]}>
                  <InputNumber min={0.01} max={2.0} step={0.05} style={{ width: '100%' }} />
                </Form.Item>
              </Col>
              <Col span={8}>
                <Form.Item name="mw" label="MW" rules={[{ required: sizingMethod !== 'annex_b' }]}>
                  <InputNumber min={1} style={{ width: '100%' }} />
                </Form.Item>
              </Col>
              <Col span={8}>
                <Form.Item name="k" label="k (Cp/Cv)" tooltip="Specific heat ratio (ideal gas Cp/Cv)" rules={[{ required: sizingMethod !== 'annex_b' }]}>
                  <InputNumber min={1.001} max={2.5} step={0.05} style={{ width: '100%' }} />
                </Form.Item>
              </Col>
            </Row>
            <Form.Item name="valve_type" label="Valve Type">
              <Select onChange={setValveType}>
                <Select.Option value="conventional">Conventional</Select.Option>
                <Select.Option value="balanced_bellows">Balanced Bellows</Select.Option>
                <Select.Option value="pilot">Pilot Operated</Select.Option>
              </Select>
            </Form.Item>
            {valveType === 'balanced_bellows' && (
              <Form.Item name="set_pressure_psig" label="Set Pressure (psig)" tooltip="Required to evaluate API 520 Fig. 31 Kb backpressure correction">
                <InputNumber min={1} style={{ width: '100%' }} />
              </Form.Item>
            )}
            <Form.Item name="num_valves" label="Parallel Valves">
              <InputNumber min={1} max={10} style={{ width: '100%' }} />
            </Form.Item>
            <Button type="primary" htmlType="submit" loading={loading} block size="large">
              CALCULATE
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
                  <Statistic title="Required Area" value={result.Required_Area_sqin} suffix="sq.in" precision={4} />
                </Col>
                <Col span={8}>
                  <Statistic title="Selected Orifice" value={result.Selected_Orifice_Letter}
                    suffix={`(${result.Selected_Orifice_Area_sqin} sq.in)`} valueStyle={{ color: '#cf1322' }} />
                </Col>
                <Col span={8}>
                  <Statistic title="Flow Regime"
                    value={result.Flow_Type}
                    valueStyle={{ color: result.Flow_Type === 'CRITICAL' ? '#389e0d' : '#fa8c16' }} />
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
              message="Awaiting Calculation — API 520 Part I §5.6 Gas/Vapor Sizing"
              description="Checks critical (Eq. 6) vs subcritical (Eq. 16) flow regime automatically and filters compatible API 526 commercial valves."
              type="info"
              showIcon
            />
          </div>
        )}
      </Col>
    </Row>
  );
}

export default GasReliefForm;
