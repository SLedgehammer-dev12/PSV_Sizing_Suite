import React, { useState } from 'react';
import {
  Card, Form, InputNumber, Button, Row, Col, Statistic, Alert, message,
} from 'antd';
import { calculateCompressiblePipe, extractApiError } from '../api';

function PipingCheckForm() {
  const [form] = Form.useForm();
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState(null);

  const onFinish = async (values) => {
    setLoading(true);
    try {
      const res = await calculateCompressiblePipe({
        w_lb_h: values.w_lb_h,
        p_in_psia: values.p_in_psia,
        t_rankine: values.t_rankine,
        mw: values.mw,
        k: values.k,
        pipe_id_in: values.pipe_id_in,
        pipe_length_ft: values.pipe_length_ft,
        z: values.z || 1.0,
        entrance_k: values.entrance_k ?? 0.5,
        set_pressure_psig: values.set_pressure_psig,
      });
      setResult(res);
      message.success('Fanno piping check completed');
    } catch (err) {
      message.error(extractApiError(err, 'Piping calculation failed'));
    } finally {
      setLoading(false);
    }
  };

  return (
    <Row gutter={24}>
      <Col span={10}>
        <Card title="Compressible Fanno Pipe Drop - Input" variant="outlined">
          <Form form={form} layout="vertical" onFinish={onFinish}
            initialValues={{
              w_lb_h: 10000, p_in_psia: 200, set_pressure_psig: 185,
              t_rankine: 560, mw: 28.97, k: 1.4, z: 1.0,
              pipe_id_in: 4.0, pipe_length_ft: 25, entrance_k: 0.5,
            }}>
            <Form.Item name="w_lb_h" label="Mass Flow Rate (lb/h)" rules={[{ required: true }]}>
              <InputNumber min={1} style={{ width: '100%' }} />
            </Form.Item>
            <Row gutter={12}>
              <Col span={12}>
                <Form.Item name="p_in_psia" label="Inlet Pressure (psia)" rules={[{ required: true }]}>
                  <InputNumber min={0.1} style={{ width: '100%' }} />
                </Form.Item>
              </Col>
              <Col span={12}>
                <Form.Item name="set_pressure_psig" label="Set Pressure (psig)" tooltip="Used for API 520 Part II 3% inlet pressure loss check" rules={[{ required: true }]}>
                  <InputNumber min={0.1} style={{ width: '100%' }} />
                </Form.Item>
              </Col>
            </Row>
            <Row gutter={12}>
              <Col span={8}>
                <Form.Item name="t_rankine" label="Temp (°R)" rules={[{ required: true }]}>
                  <InputNumber min={100} style={{ width: '100%' }} />
                </Form.Item>
              </Col>
              <Col span={8}>
                <Form.Item name="mw" label="MW" rules={[{ required: true }]}>
                  <InputNumber min={1} style={{ width: '100%' }} />
                </Form.Item>
              </Col>
              <Col span={8}>
                <Form.Item name="k" label="k (Cp/Cv)" rules={[{ required: true }]}>
                  <InputNumber min={1.01} max={2.5} step={0.05} style={{ width: '100%' }} />
                </Form.Item>
              </Col>
            </Row>
            <Row gutter={12}>
              <Col span={8}>
                <Form.Item name="pipe_id_in" label="Pipe ID (in)" rules={[{ required: true }]}>
                  <InputNumber min={0.2} style={{ width: '100%' }} />
                </Form.Item>
              </Col>
              <Col span={8}>
                <Form.Item name="pipe_length_ft" label="Length (ft)" rules={[{ required: true }]}>
                  <InputNumber min={0} style={{ width: '100%' }} />
                </Form.Item>
              </Col>
              <Col span={8}>
                <Form.Item name="entrance_k" label="K_ent">
                  <InputNumber min={0} step={0.1} style={{ width: '100%' }} />
                </Form.Item>
              </Col>
            </Row>
            <Button type="primary" htmlType="submit" loading={loading} block size="large">
              CHECK FANNO PIPING
            </Button>
          </Form>
        </Card>
      </Col>
      <Col span={14}>
        {result && (
          <Card title="Fanno Compressible Flow Results" variant="outlined">
            {result.inlet_rule && (
              <Alert
                type={result.inlet_rule.passes ? 'success' : 'error'}
                showIcon
                message={
                  result.inlet_rule.passes
                    ? `API 520 3% Inlet Rule PASS (${Number(result.inlet_rule.delta_p_pct).toFixed(2)}% <= 3.0%)`
                    : result.inlet_rule.message
                }
                style={{ marginBottom: 16 }}
              />
            )}
            <Row gutter={16}>
              <Col span={6}>
                <Statistic title="Delta P" value={result.delta_p_psi} precision={3} suffix="psi" />
              </Col>
              <Col span={6}>
                <Statistic title="Outlet P" value={result.p_out_psia} precision={2} suffix="psia" />
              </Col>
              <Col span={6}>
                <Statistic title="Inlet / Outlet Ma" value={`${result.mach_in.toFixed(3)} / ${result.mach_out.toFixed(3)}`} />
              </Col>
              <Col span={6}>
                <Statistic title="Choked Exit" value={result.choked ? 'YES' : 'NO'} />
              </Col>
            </Row>
          </Card>
        )}
        {!result && (
          <div className="psv-empty-state">
            <Alert
              message="Awaiting Calculation — API 520 Part II Compressible Fanno Pipe Flow"
              description="Computes adiabatic compressible pressure drop, inlet/outlet Mach numbers, exit choking, and evaluates the 3% set-pressure inlet loss rule."
              type="info"
              showIcon
            />
          </div>
        )}
      </Col>
    </Row>
  );
}

export default PipingCheckForm;
