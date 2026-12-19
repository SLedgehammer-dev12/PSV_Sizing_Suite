import React, { useState } from 'react';
import {
  Card, Form, InputNumber, Button, Row, Col, Statistic,
  Table, Alert, Divider, Space, message,
} from 'antd';
import { calculateFireUnwetted, getValvesSafe, downloadGeometry3D, extractApiError } from '../api';

function FireUnwettedForm() {
  const [form] = Form.useForm();
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState(null);
  const [valves, setValves] = useState([]);

  const valveColumns = [
    { title: 'Manufacturer', dataIndex: 'manufacturer', key: 'manufacturer' },
    { title: 'Series', dataIndex: 'series', key: 'series' },
    { title: 'Model', dataIndex: 'model_code', key: 'model_code' },
    { title: 'Area (mm²)', dataIndex: 'actual_area_mm2', key: 'actual_area_mm2' },
  ];

  const onFinish = async (values) => {
    setLoading(true);
    try {
      const res = await calculateFireUnwetted({
        a_exposed_sqft: values.a_exposed_sqft,
        p1_psia: values.p1_psia,
        t_gas_rankine: values.t_gas_rankine,
        t_wall_rankine: values.t_wall_rankine,
        k: values.k || 1.2,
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
        <Card title="Fire Unwetted Relief - Input" variant="outlined">
          <Form form={form} layout="vertical" onFinish={onFinish}
            initialValues={{
              a_exposed_sqft: 200, p1_psia: 250,
              t_gas_rankine: 600, t_wall_rankine: 1560, k: 1.2,
            }}>
            <Form.Item name="a_exposed_sqft" label="Exposed Vessel Area (sq.ft)" tooltip="Total external surface area exposed to fire" rules={[{ required: true }]}>
              <InputNumber min={1} style={{ width: '100%' }} />
            </Form.Item>
            <Form.Item name="p1_psia" label="Relieving Pressure P1 (psia)" rules={[{ required: true }]}>
              <InputNumber min={1} style={{ width: '100%' }} />
            </Form.Item>
            <Row gutter={12}>
              <Col span={12}>
                <Form.Item name="t_gas_rankine" label="Gas Temp Tg (°R)" rules={[{ required: true }]}>
                  <InputNumber min={100} style={{ width: '100%' }} />
                </Form.Item>
              </Col>
              <Col span={12}>
                <Form.Item name="t_wall_rankine" label="Wall Temp Tw (°R)" tooltip="Carbon steel typical max ~1560 °R (1100 °F)" rules={[{ required: true }]}>
                  <InputNumber min={100} style={{ width: '100%' }} />
                </Form.Item>
              </Col>
            </Row>
            <Form.Item name="k" label="Specific Heat Ratio k" tooltip="Used for C(k) in API 521 Eq. (9)-(11)">
              <InputNumber min={1.01} max={2.5} step={0.05} style={{ width: '100%' }} />
            </Form.Item>
            <Button type="primary" htmlType="submit" loading={loading} block size="large" danger>
              CALCULATE UNWETTED FIRE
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
              <Row gutter={16}>
                <Col span={8}>
                  <Statistic title="F' Factor" value={result.F_Prime} precision={5} />
                </Col>
                <Col span={8}>
                  <Statistic title="Required Area" value={result.Required_Area_sqin} precision={4} suffix="sq.in" />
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
              message="Awaiting Calculation — API 521 §4.4.13.2.4 Unwetted Fire"
              description="Computes unwetted gas-filled vessel factor F' (with C(k) and 0.01 USC floor) and selects the required API 526 orifice."
              type="warning"
              showIcon
            />
          </div>
        )}
      </Col>
    </Row>
  );
}

export default FireUnwettedForm;
