import React, { useState } from 'react';
import { ConfigProvider, Layout, Menu, Tag, Typography } from 'antd';
import {
  ExperimentOutlined, FireOutlined, HeatMapOutlined,
  SettingOutlined, ThunderboltOutlined, ApiOutlined,
} from '@ant-design/icons';
import LiquidReliefForm from './components/LiquidReliefForm';
import GasReliefForm from './components/GasReliefForm';
import TwoPhaseForm from './components/TwoPhaseForm';
import FireWettedForm from './components/FireWettedForm';
import FireUnwettedForm from './components/FireUnwettedForm';
import ThermalExpansionForm from './components/ThermalExpansionForm';
import PipingCheckForm from './components/PipingCheckForm';
import UnitConverterPanel from './components/UnitConverterPanel';
import SelfTestAndApiPanel from './components/SelfTestAndApiPanel';
import './App.css';

const { Header, Content, Sider } = Layout;
const { Title, Text } = Typography;

const MODULE_META = {
  liquid: { label: 'Liquid Relief', standard: 'API 520 Part I §5.8 (Liquid & Kv Eq. 34)' },
  gas: { label: 'Gas/Vapor Relief', standard: 'API 520 Part I §5.6 (Critical & Subcritical Gas)' },
  twophase: { label: 'Two-Phase', standard: 'API 520 Part I Annex C (Omega Method)' },
  fire: { label: 'Fire Wetted', standard: 'API 521 §4.4.13 (Fire Wetted Load)' },
  fire_unwetted: { label: 'Fire Unwetted', standard: 'API 521 §4.4.13.2.4 (Unwetted Gas Vessel)' },
  thermal: { label: 'Thermal Expansion', standard: 'API 521 §4.4.12 (Hydraulic Expansion)' },
  piping: { label: 'Fanno Piping', standard: 'API 520 Part II §4.2.1 (Compressible 3% Inlet Check)' },
  units: { label: 'Unit Converter', standard: 'SI / USC Engineering Conversions' },
  api: { label: 'API Reference', standard: 'IQ/OQ Benchmark Self-Test & Health' },
};

const SWISS_THEME = {
  token: {
    colorPrimary: '#1E3A5F',
    colorBgLayout: '#F8FAFC',
    colorBgContainer: '#FFFFFF',
    colorBorderSecondary: '#E4E7EB',
    colorText: '#0F172A',
    colorTextSecondary: '#475569',
    borderRadius: 6,
    fontFamily: "'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif",
  },
};

function App() {
  const [collapsed, setCollapsed] = useState(false);
  const [selectedKey, setSelectedKey] = useState('liquid');

  const items = [
    { key: 'liquid', icon: <ExperimentOutlined />, label: 'Liquid Relief' },
    { key: 'gas', icon: <HeatMapOutlined />, label: 'Gas/Vapor Relief' },
    { key: 'twophase', icon: <ThunderboltOutlined />, label: 'Two-Phase' },
    { key: 'fire', icon: <FireOutlined />, label: 'Fire Wetted' },
    { key: 'fire_unwetted', icon: <FireOutlined />, label: 'Fire Unwetted' },
    { key: 'thermal', icon: <SettingOutlined />, label: 'Thermal Expansion' },
    { key: 'piping', icon: <SettingOutlined />, label: 'Fanno Piping' },
    { key: 'units', icon: <SettingOutlined />, label: 'Unit Converter' },
    { key: 'api', icon: <ApiOutlined />, label: 'API Reference' },
  ];

  const renderContent = (key) => {
    switch (key) {
      case 'liquid': return <LiquidReliefForm />;
      case 'gas': return <GasReliefForm />;
      case 'twophase': return <TwoPhaseForm />;
      case 'fire': return <FireWettedForm />;
      case 'fire_unwetted': return <FireUnwettedForm />;
      case 'thermal': return <ThermalExpansionForm />;
      case 'piping': return <PipingCheckForm />;
      case 'units': return <UnitConverterPanel />;
      case 'api': return <SelfTestAndApiPanel />;
      default: return <LiquidReliefForm />;
    }
  };

  const activeMeta = MODULE_META[selectedKey] || MODULE_META.liquid;

  return (
    <ConfigProvider theme={SWISS_THEME}>
      <Layout style={{ minHeight: '100vh', background: '#F8FAFC' }}>
        <Sider
          collapsible
          collapsed={collapsed}
          onCollapse={setCollapsed}
          theme="light"
          style={{ borderRight: '1px solid #E4E7EB', background: '#FFFFFF' }}
        >
          <div style={{
            height: 60,
            display: 'flex',
            alignItems: 'center',
            justifyContent: collapsed ? 'center' : 'flex-start',
            padding: collapsed ? 0 : '0 16px',
            borderBottom: '1px solid #E4E7EB',
          }}>
            <Title level={5} style={{ color: '#1E3A5F', margin: 0, fontWeight: 700, letterSpacing: '-0.02em' }}>
              {collapsed ? 'PSV' : 'PSV Sizing Suite'}
            </Title>
          </div>
          <Menu
            mode="inline"
            selectedKeys={[selectedKey]}
            onSelect={({ key }) => setSelectedKey(key)}
            items={items}
            style={{ borderRight: 0, paddingTop: 8 }}
          />
        </Sider>
        <Layout style={{ background: '#F8FAFC' }}>
          <Header style={{
            background: '#FFFFFF',
            padding: '0 24px',
            borderBottom: '1px solid #E4E7EB',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            height: 60,
          }}>
            <div>
              <Title level={4} style={{ margin: 0, color: '#0F172A', lineHeight: 1.2 }}>
                {activeMeta.label}
              </Title>
              <Text type="secondary" style={{ fontSize: 12 }}>
                {activeMeta.standard}
              </Text>
            </div>
            <Tag color="blue" style={{ margin: 0, fontWeight: 600 }}>v2.4.0</Tag>
          </Header>
          <Content style={{ margin: 24 }}>
            {renderContent(selectedKey)}
          </Content>
        </Layout>
      </Layout>
    </ConfigProvider>
  );
}

export default App;
