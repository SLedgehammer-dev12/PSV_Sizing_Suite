import React, { useState } from 'react';
import {
  Card, Form, InputNumber, Select, Button, Row, Col, Statistic, Alert, Space, message,
} from 'antd';
import { convertUnits, extractApiError } from '../api';

const UNIT_CATEGORIES = {
  Pressure: ['barg', 'psia', 'bara'],
  Temperature: ['degC', 'degF', 'degR'],
  'Mass Flow': ['kg/h', 'lb/h', 'kg/s'],
  'Volume Flow': ['m3/h', 'US_gpm', 'L/min'],
  Area: ['mm2', 'sqin', 'm2', 'sqft'],
  'Heat Power': ['kW', 'BTU/h', 'kcal/h'],
  Enthalpy: ['kJ/kg', 'Btu/lb', 'kcal/kg'],
};

function UnitConverterPanel() {
  const [form] = Form.useForm();
  const [category, setCategory] = useState('Pressure');
  const [loading, setLoading] = useState(false);
  const [converted, setConverted] = useState(null);

  const units = UNIT_CATEGORIES[category] || UNIT_CATEGORIES.Pressure;

  const onCategoryChange = (cat) => {
    setCategory(cat);
    const list = UNIT_CATEGORIES[cat] || ['barg', 'psia'];
    form.setFieldsValue({ from_unit: list[0], to_unit: list[1] || list[0] });
    setConverted(null);
  };

  const onFinish = async (values) => {
    setLoading(true);
    try {
      const res = await convertUnits({
        value: values.value,
        from_unit: values.from_unit,
        to_unit: values.to_unit,
      });
      setConverted(res);
    } catch (err) {
      message.error(extractApiError(err, 'Conversion failed'));
    } finally {
      setLoading(false);
    }
  };

  const swapUnits = () => {
    const f = form.getFieldValue('from_unit');
    const t = form.getFieldValue('to_unit');
    form.setFieldsValue({ from_unit: t, to_unit: f });
  };

  return (
    <Row gutter={24}>
      <Col span={10}>
        <Card title="Engineering Unit Converter" variant="outlined">
          <Form
            form={form}
            layout="vertical"
            onFinish={onFinish}
            initialValues={{ category: 'Pressure', value: 10.0, from_unit: 'barg', to_unit: 'psia' }}
          >
            <Form.Item name="category" label="Quantity Category">
              <Select onChange={onCategoryChange}>
                {Object.keys(UNIT_CATEGORIES).map((k) => (
                  <Select.Option key={k} value={k}>{k}</Select.Option>
                ))}
              </Select>
            </Form.Item>
            <Form.Item name="value" label="Value" rules={[{ required: true }]}>
              <InputNumber style={{ width: '100%' }} step={0.1} />
            </Form.Item>
            <Row gutter={8} align="bottom">
              <Col span={10}>
                <Form.Item name="from_unit" label="From">
                  <Select>{units.map((u) => <Select.Option key={u} value={u}>{u}</Select.Option>)}</Select>
                </Form.Item>
              </Col>
              <Col span={4} style={{ marginBottom: 24, textAlign: 'center' }}>
                <Button onClick={swapUnits}>Swap</Button>
              </Col>
              <Col span={10}>
                <Form.Item name="to_unit" label="To">
                  <Select>{units.map((u) => <Select.Option key={u} value={u}>{u}</Select.Option>)}</Select>
                </Form.Item>
              </Col>
            </Row>
            <Button type="primary" htmlType="submit" loading={loading} block size="large">
              CONVERT
            </Button>
          </Form>
        </Card>
      </Col>
      <Col span={14}>
        {converted ? (
          <Card title="Converted Value" variant="outlined">
            <Space direction="vertical" style={{ width: '100%' }}>
              <Statistic
                title={`${converted.value} ${converted.from} =`}
                value={Number(converted.result).toPrecision(7)}
                suffix={converted.to}
              />
            </Space>
          </Card>
        ) : (
          <div className="psv-empty-state">
            <Alert
              message="Quick SI / USC Engineering Unit Converter"
              description="Convert pressure (barg/bara/psia), temperature, mass/volume flow, area, heat load, and enthalpy using the API 520/521 converter service."
              type="info"
              showIcon
            />
          </div>
        )}
      </Col>
    </Row>
  );
}

export default UnitConverterPanel;
