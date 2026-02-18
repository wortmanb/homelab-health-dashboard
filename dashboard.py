#!/usr/bin/env python3
"""
Homelab Health Dashboard - Web UI for monitoring all homelab services
Combines k8s, Elasticsearch, Home Assistant, Vault, and system health in one view
"""

import json
import subprocess
import urllib.request
import urllib.error
import os
import time
import threading
from datetime import datetime, timedelta
from http.server import HTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs
import base64

# Configuration
CONFIG = {
    'port': 8767,
    'refresh_interval': 30,  # seconds
    'services': {
        'kubernetes': {
            'name': 'Kubernetes Cluster',
            'check_cmd': ['kubectl', 'get', 'nodes', '-o', 'json'],
            'timeout': 10
        },
        'elasticsearch': {
            'name': 'Elasticsearch Cluster',
            'url': 'http://localhost:9200/_cluster/health',
            'timeout': 5
        },
        'vault': {
            'name': 'HashiCorp Vault',
            'check_cmd': ['vault', 'status', '-format=json'],
            'timeout': 5,
            'env': {'VAULT_ADDR': 'https://vault.lab.thewortmans.org:8200', 'VAULT_SKIP_VERIFY': '1'}
        },
        'homeassistant': {
            'name': 'Home Assistant',
            'url': 'https://bxbebqgpsk8pen6w78bbp90jcmmxmigz.ui.nabu.casa/api/states',
            'headers': {'Authorization': 'Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpc3MiOiI4ZTdkM2JjOWZkNmE0Mjc1ODNlMjY0ZWQwN2NmYTAzNyIsImlhdCI6MTc3MDQ4NDY5MiwiZXhwIjoyMDg1ODQ0NjkyfQ.0gywpQzYX54HPCvUV3pVo4ZD0K6llagG0nxe7E9HArg'},
            'timeout': 10
        },
        'openclaw': {
            'name': 'OpenClaw Gateway',
            'check_cmd': ['pgrep', '-f', 'openclaw'],
            'url': 'http://localhost:18789/api/status',
            'timeout': 5
        }
    }
}

# Global health data
health_data = {}
last_update = None

def run_command(cmd, timeout=10, env=None):
    """Run command with timeout and return (success, output, error)"""
    try:
        full_env = os.environ.copy()
        if env:
            full_env.update(env)
        
        result = subprocess.run(
            cmd, 
            capture_output=True, 
            text=True, 
            timeout=timeout,
            env=full_env
        )
        return result.returncode == 0, result.stdout, result.stderr
    except subprocess.TimeoutExpired:
        return False, "", f"Command timed out after {timeout}s"
    except FileNotFoundError:
        return False, "", f"Command not found: {cmd[0]}"
    except Exception as e:
        return False, "", str(e)

def http_check(url, timeout=5, headers=None):
    """Make HTTP request and return (success, status_code, content)"""
    try:
        req = urllib.request.Request(url)
        if headers:
            for key, value in headers.items():
                req.add_header(key, value)
        
        with urllib.request.urlopen(req, timeout=timeout) as response:
            content = response.read().decode('utf-8')
            return True, response.status, content
    except urllib.error.HTTPError as e:
        return False, e.code, str(e)
    except urllib.error.URLError as e:
        return False, 0, str(e)
    except Exception as e:
        return False, 0, str(e)

def check_kubernetes():
    """Check Kubernetes cluster health"""
    success, output, error = run_command(CONFIG['services']['kubernetes']['check_cmd'])
    
    if not success:
        return {
            'status': 'error',
            'message': f"kubectl failed: {error}",
            'details': {}
        }
    
    try:
        data = json.loads(output)
        nodes = data.get('items', [])
        
        total_nodes = len(nodes)
        ready_nodes = 0
        node_details = []
        
        for node in nodes:
            name = node['metadata']['name']
            conditions = node.get('status', {}).get('conditions', [])
            ready = False
            
            for condition in conditions:
                if condition['type'] == 'Ready' and condition['status'] == 'True':
                    ready = True
                    ready_nodes += 1
                    break
            
            node_details.append({
                'name': name,
                'ready': ready,
                'version': node.get('status', {}).get('nodeInfo', {}).get('kubeletVersion', 'Unknown')
            })
        
        # Check pods in problematic namespaces
        pod_success, pod_output, pod_error = run_command([
            'kubectl', 'get', 'pods', '--all-namespaces', 
            '--field-selector=status.phase!=Running,status.phase!=Succeeded', 
            '-o', 'json'
        ])
        
        problem_pods = 0
        if pod_success:
            try:
                pod_data = json.loads(pod_output)
                problem_pods = len(pod_data.get('items', []))
            except:
                pass
        
        status = 'healthy' if ready_nodes == total_nodes and problem_pods == 0 else ('warning' if ready_nodes > 0 else 'error')
        
        return {
            'status': status,
            'message': f"{ready_nodes}/{total_nodes} nodes ready, {problem_pods} problem pods",
            'details': {
                'nodes': node_details,
                'problem_pods': problem_pods
            }
        }
    except json.JSONDecodeError as e:
        return {
            'status': 'error',
            'message': f"Failed to parse kubectl output: {e}",
            'details': {}
        }

def check_elasticsearch():
    """Check Elasticsearch cluster health"""
    success, status_code, content = http_check(CONFIG['services']['elasticsearch']['url'])
    
    if not success:
        return {
            'status': 'error',
            'message': f"HTTP request failed: {content}",
            'details': {}
        }
    
    try:
        data = json.loads(content)
        cluster_status = data.get('status', 'unknown').lower()
        
        status_map = {
            'green': 'healthy',
            'yellow': 'warning', 
            'red': 'error'
        }
        
        return {
            'status': status_map.get(cluster_status, 'error'),
            'message': f"Cluster {cluster_status}, {data.get('number_of_nodes', 0)} nodes, {data.get('active_shards', 0)} shards",
            'details': {
                'cluster_name': data.get('cluster_name'),
                'nodes': data.get('number_of_nodes', 0),
                'active_shards': data.get('active_shards', 0),
                'unassigned_shards': data.get('unassigned_shards', 0)
            }
        }
    except json.JSONDecodeError as e:
        return {
            'status': 'error',
            'message': f"Failed to parse ES response: {e}",
            'details': {}
        }

def check_vault():
    """Check HashiCorp Vault status"""
    service = CONFIG['services']['vault']
    success, output, error = run_command(service['check_cmd'], env=service.get('env', {}))
    
    if not success:
        return {
            'status': 'error',
            'message': f"vault status failed: {error}",
            'details': {}
        }
    
    try:
        data = json.loads(output)
        sealed = data.get('sealed', True)
        
        status = 'healthy' if not sealed else 'warning'
        message = "Unsealed and ready" if not sealed else "Sealed (expected)"
        
        return {
            'status': status,
            'message': message,
            'details': {
                'version': data.get('version'),
                'cluster_name': data.get('cluster_name'),
                'sealed': sealed
            }
        }
    except json.JSONDecodeError as e:
        return {
            'status': 'error',
            'message': f"Failed to parse vault output: {e}",
            'details': {}
        }

def check_homeassistant():
    """Check Home Assistant connectivity"""
    service = CONFIG['services']['homeassistant']
    success, status_code, content = http_check(
        service['url'], 
        headers=service.get('headers', {}),
        timeout=service['timeout']
    )
    
    if not success:
        return {
            'status': 'error',
            'message': f"HA API request failed: {content}",
            'details': {}
        }
    
    try:
        data = json.loads(content)
        entity_count = len(data) if isinstance(data, list) else 0
        
        # Count unavailable entities
        unavailable = 0
        if isinstance(data, list):
            for entity in data:
                if entity.get('state') == 'unavailable':
                    unavailable += 1
        
        status = 'healthy' if unavailable < entity_count * 0.05 else 'warning'  # <5% unavailable = healthy
        
        return {
            'status': status,
            'message': f"{entity_count} entities, {unavailable} unavailable",
            'details': {
                'total_entities': entity_count,
                'unavailable_entities': unavailable
            }
        }
    except json.JSONDecodeError as e:
        return {
            'status': 'error',
            'message': f"Failed to parse HA response: {e}",
            'details': {}
        }

def check_openclaw():
    """Check OpenClaw Gateway status"""
    # First check if process is running
    success, output, error = run_command(CONFIG['services']['openclaw']['check_cmd'])
    
    if not success or not output.strip():
        return {
            'status': 'error',
            'message': "OpenClaw process not running",
            'details': {}
        }
    
    # Try HTTP health check
    service = CONFIG['services']['openclaw']
    http_success, status_code, content = http_check(service['url'])
    
    if http_success:
        return {
            'status': 'healthy',
            'message': f"Process running, HTTP OK ({status_code})",
            'details': {'process_count': len(output.strip().split('\n'))}
        }
    else:
        return {
            'status': 'warning',
            'message': f"Process running, HTTP failed: {content}",
            'details': {'process_count': len(output.strip().split('\n'))}
        }

def check_system_resources():
    """Check system resources (disk, memory, load)"""
    details = {}
    warnings = []
    
    # Disk usage
    try:
        success, output, error = run_command(['df', '-h', '/'])
        if success:
            lines = output.strip().split('\n')
            if len(lines) > 1:
                fields = lines[1].split()
                if len(fields) >= 5:
                    usage_pct = int(fields[4].rstrip('%'))
                    details['disk_usage'] = f"{fields[2]}/{fields[1]} ({usage_pct}%)"
                    if usage_pct > 80:
                        warnings.append(f"Disk usage high: {usage_pct}%")
    except:
        pass
    
    # Memory usage
    try:
        success, output, error = run_command(['free', '-h'])
        if success:
            lines = output.strip().split('\n')
            if len(lines) > 1:
                fields = lines[1].split()
                if len(fields) >= 3:
                    details['memory'] = f"Used: {fields[2]}, Available: {fields[6] if len(fields) > 6 else 'Unknown'}"
    except:
        pass
    
    # Load average
    try:
        with open('/proc/loadavg', 'r') as f:
            load = f.read().strip().split()[:3]
            details['load_avg'] = f"{load[0]}, {load[1]}, {load[2]}"
            if float(load[0]) > 8.0:  # Adjust based on CPU count
                warnings.append(f"High load: {load[0]}")
    except:
        pass
    
    status = 'warning' if warnings else 'healthy'
    message = '; '.join(warnings) if warnings else "System resources normal"
    
    return {
        'status': status,
        'message': message,
        'details': details
    }

def update_health_data():
    """Update all health data"""
    global health_data, last_update
    
    health_data = {
        'kubernetes': check_kubernetes(),
        'elasticsearch': check_elasticsearch(),
        'vault': check_vault(),
        'homeassistant': check_homeassistant(),
        'openclaw': check_openclaw(),
        'system': check_system_resources()
    }
    
    last_update = datetime.now()
    print(f"Health data updated at {last_update.strftime('%H:%M:%S')}")

def background_update():
    """Background thread to update health data periodically"""
    while True:
        try:
            update_health_data()
        except Exception as e:
            print(f"Background update error: {e}")
        
        time.sleep(CONFIG['refresh_interval'])

class HealthDashboardHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        # Suppress default logging
        pass
    
    def do_GET(self):
        parsed = urlparse(self.path)
        
        if parsed.path == '/':
            self.serve_dashboard()
        elif parsed.path == '/api/health':
            self.serve_health_api()
        elif parsed.path == '/api/refresh':
            self.handle_refresh()
        else:
            self.send_error(404)
    
    def serve_dashboard(self):
        """Serve the main dashboard HTML"""
        html = self.get_dashboard_html()
        
        self.send_response(200)
        self.send_header('Content-Type', 'text/html')
        self.send_header('Content-Length', len(html.encode()))
        self.end_headers()
        self.wfile.write(html.encode())
    
    def serve_health_api(self):
        """Serve health data as JSON"""
        data = {
            'health': health_data,
            'last_update': last_update.isoformat() if last_update else None,
            'next_update': (last_update + timedelta(seconds=CONFIG['refresh_interval'])).isoformat() if last_update else None
        }
        
        json_data = json.dumps(data, indent=2)
        
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', len(json_data.encode()))
        self.end_headers()
        self.wfile.write(json_data.encode())
    
    def handle_refresh(self):
        """Handle manual refresh request"""
        try:
            update_health_data()
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            response = json.dumps({'status': 'ok', 'updated_at': last_update.isoformat()})
            self.send_header('Content-Length', len(response.encode()))
            self.end_headers()
            self.wfile.write(response.encode())
        except Exception as e:
            self.send_response(500)
            self.send_header('Content-Type', 'application/json')
            response = json.dumps({'status': 'error', 'message': str(e)})
            self.send_header('Content-Length', len(response.encode()))
            self.end_headers()
            self.wfile.write(response.encode())
    
    def get_dashboard_html(self):
        """Generate the dashboard HTML"""
        return '''<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Homelab Health Dashboard</title>
    <style>
        @import url('https://fonts.googleapis.com/css2?family=Inter:wght@300;400;600;700&display=swap');
        
        * { margin: 0; padding: 0; box-sizing: border-box; }
        
        :root {
            --bg-dark: #0a0a1a;
            --bg-mid: #1a1a2e;
            --bg-card: #16213e;
            --border: #2a2a3a;
            --text-primary: #ffffff;
            --text-secondary: #b0b0b0;
            --text-muted: #707070;
            --status-healthy: #4ade80;
            --status-warning: #fbbf24;
            --status-error: #f87171;
            --accent: #3b82f6;
        }
        
        body {
            font-family: 'Inter', -apple-system, sans-serif;
            background: linear-gradient(135deg, var(--bg-dark) 0%, #0d1421 50%, var(--bg-dark) 100%);
            color: var(--text-primary);
            min-height: 100vh;
            padding: 20px;
        }
        
        .container {
            max-width: 1200px;
            margin: 0 auto;
        }
        
        .header {
            text-align: center;
            margin-bottom: 40px;
        }
        
        .header h1 {
            font-size: 2.5rem;
            font-weight: 700;
            margin-bottom: 10px;
            background: linear-gradient(135deg, var(--accent), #8b5cf6);
            -webkit-background-clip: text;
            -webkit-text-fill-color: transparent;
            background-clip: text;
        }
        
        .header .subtitle {
            font-size: 1.1rem;
            color: var(--text-secondary);
            margin-bottom: 20px;
        }
        
        .controls {
            display: flex;
            justify-content: center;
            gap: 15px;
            margin-bottom: 10px;
        }
        
        .btn {
            background: var(--bg-card);
            border: 1px solid var(--border);
            color: var(--text-primary);
            padding: 10px 20px;
            border-radius: 8px;
            cursor: pointer;
            font-family: inherit;
            font-size: 0.9rem;
            transition: all 0.3s;
        }
        
        .btn:hover {
            background: var(--accent);
            border-color: var(--accent);
            transform: translateY(-2px);
        }
        
        .btn:disabled {
            opacity: 0.5;
            cursor: not-allowed;
            transform: none;
        }
        
        .last-update {
            text-align: center;
            font-size: 0.9rem;
            color: var(--text-muted);
            margin-bottom: 30px;
        }
        
        .services-grid {
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(350px, 1fr));
            gap: 20px;
        }
        
        .service-card {
            background: var(--bg-card);
            border: 1px solid var(--border);
            border-radius: 12px;
            padding: 20px;
            transition: all 0.3s;
        }
        
        .service-card:hover {
            border-color: var(--accent);
            box-shadow: 0 8px 32px rgba(59, 130, 246, 0.1);
            transform: translateY(-2px);
        }
        
        .service-header {
            display: flex;
            align-items: center;
            justify-content: space-between;
            margin-bottom: 15px;
        }
        
        .service-name {
            font-size: 1.2rem;
            font-weight: 600;
            color: var(--text-primary);
        }
        
        .status-badge {
            padding: 6px 12px;
            border-radius: 20px;
            font-size: 0.8rem;
            font-weight: 600;
            text-transform: uppercase;
            letter-spacing: 0.5px;
        }
        
        .status-healthy { background: var(--status-healthy); color: #000; }
        .status-warning { background: var(--status-warning); color: #000; }
        .status-error { background: var(--status-error); color: #fff; }
        .status-unknown { background: var(--text-muted); color: #fff; }
        
        .service-message {
            font-size: 0.95rem;
            color: var(--text-secondary);
            margin-bottom: 15px;
            line-height: 1.4;
        }
        
        .service-details {
            font-size: 0.85rem;
            color: var(--text-muted);
        }
        
        .detail-item {
            display: flex;
            justify-content: space-between;
            padding: 4px 0;
            border-bottom: 1px solid var(--border);
        }
        
        .detail-item:last-child {
            border-bottom: none;
        }
        
        .loading {
            text-align: center;
            padding: 40px;
            color: var(--text-muted);
        }
        
        .spinner {
            display: inline-block;
            width: 20px;
            height: 20px;
            border: 2px solid var(--border);
            border-radius: 50%;
            border-top-color: var(--accent);
            animation: spin 1s ease-in-out infinite;
            margin-right: 10px;
        }
        
        @keyframes spin {
            to { transform: rotate(360deg); }
        }
        
        @media (max-width: 768px) {
            .services-grid {
                grid-template-columns: 1fr;
            }
            
            .header h1 {
                font-size: 2rem;
            }
            
            .controls {
                flex-direction: column;
                align-items: center;
            }
        }
        
        .error-message {
            background: rgba(248, 113, 113, 0.1);
            border: 1px solid var(--status-error);
            color: var(--status-error);
            padding: 15px;
            border-radius: 8px;
            margin-bottom: 20px;
            text-align: center;
        }
    </style>
</head>
<body>
    <div class="container">
        <div class="header">
            <h1>🏠 Homelab Health</h1>
            <div class="subtitle">Real-time status of all homelab services</div>
            
            <div class="controls">
                <button class="btn" onclick="refreshData()">🔄 Refresh Now</button>
                <button class="btn" onclick="toggleAutoRefresh()" id="autoRefreshBtn">⏸️ Pause Auto-Refresh</button>
            </div>
            
            <div class="last-update" id="lastUpdate">Loading...</div>
        </div>
        
        <div id="errorMessage" class="error-message" style="display: none;"></div>
        
        <div class="services-grid" id="servicesGrid">
            <div class="loading">
                <div class="spinner"></div>
                Loading health data...
            </div>
        </div>
    </div>

    <script>
        let autoRefreshEnabled = true;
        let refreshInterval;
        
        const serviceNames = {
            'kubernetes': '☸️ Kubernetes',
            'elasticsearch': '🔍 Elasticsearch', 
            'vault': '🔐 Vault',
            'homeassistant': '🏠 Home Assistant',
            'openclaw': '🤖 OpenClaw',
            'system': '💻 System Resources'
        };
        
        function formatTimestamp(isoString) {
            const date = new Date(isoString);
            return date.toLocaleString();
        }
        
        function formatDetails(details) {
            if (!details || Object.keys(details).length === 0) {
                return '';
            }
            
            let html = '<div class="service-details">';
            for (const [key, value] of Object.entries(details)) {
                const label = key.replace(/_/g, ' ').replace(/\\b\\w/g, l => l.toUpperCase());
                html += `<div class="detail-item">
                    <span>${label}:</span>
                    <span>${value}</span>
                </div>`;
            }
            html += '</div>';
            return html;
        }
        
        function renderServices(healthData) {
            const grid = document.getElementById('servicesGrid');
            
            if (!healthData || Object.keys(healthData).length === 0) {
                grid.innerHTML = '<div class="loading">No health data available</div>';
                return;
            }
            
            let html = '';
            
            for (const [service, data] of Object.entries(healthData)) {
                const name = serviceNames[service] || service;
                const status = data.status || 'unknown';
                const message = data.message || 'No status message';
                const details = formatDetails(data.details);
                
                html += `
                <div class="service-card">
                    <div class="service-header">
                        <div class="service-name">${name}</div>
                        <div class="status-badge status-${status}">${status}</div>
                    </div>
                    <div class="service-message">${message}</div>
                    ${details}
                </div>
                `;
            }
            
            grid.innerHTML = html;
        }
        
        function showError(message) {
            const errorDiv = document.getElementById('errorMessage');
            errorDiv.textContent = message;
            errorDiv.style.display = 'block';
            setTimeout(() => {
                errorDiv.style.display = 'none';
            }, 5000);
        }
        
        function updateLastUpdateTime(timestamp) {
            const lastUpdateDiv = document.getElementById('lastUpdate');
            if (timestamp) {
                lastUpdateDiv.textContent = `Last updated: ${formatTimestamp(timestamp)}`;
            } else {
                lastUpdateDiv.textContent = 'Never updated';
            }
        }
        
        async function loadHealthData() {
            try {
                const response = await fetch('/api/health');
                if (!response.ok) {
                    throw new Error(`HTTP ${response.status}: ${response.statusText}`);
                }
                
                const data = await response.json();
                renderServices(data.health);
                updateLastUpdateTime(data.last_update);
                
            } catch (error) {
                console.error('Failed to load health data:', error);
                showError(`Failed to load health data: ${error.message}`);
            }
        }
        
        async function refreshData() {
            const btn = document.querySelector('.btn');
            const originalText = btn.textContent;
            btn.disabled = true;
            btn.innerHTML = '<div class="spinner"></div> Refreshing...';
            
            try {
                const response = await fetch('/api/refresh', { method: 'GET' });
                if (!response.ok) {
                    throw new Error(`HTTP ${response.status}: ${response.statusText}`);
                }
                
                // Reload data after refresh
                await loadHealthData();
                
            } catch (error) {
                console.error('Failed to refresh data:', error);
                showError(`Failed to refresh: ${error.message}`);
            } finally {
                btn.disabled = false;
                btn.textContent = originalText;
            }
        }
        
        function toggleAutoRefresh() {
            const btn = document.getElementById('autoRefreshBtn');
            autoRefreshEnabled = !autoRefreshEnabled;
            
            if (autoRefreshEnabled) {
                btn.textContent = '⏸️ Pause Auto-Refresh';
                startAutoRefresh();
            } else {
                btn.textContent = '▶️ Resume Auto-Refresh';
                stopAutoRefresh();
            }
        }
        
        function startAutoRefresh() {
            if (refreshInterval) clearInterval(refreshInterval);
            refreshInterval = setInterval(loadHealthData, 30000); // 30 seconds
        }
        
        function stopAutoRefresh() {
            if (refreshInterval) {
                clearInterval(refreshInterval);
                refreshInterval = null;
            }
        }
        
        // Initialize
        document.addEventListener('DOMContentLoaded', () => {
            loadHealthData();
            if (autoRefreshEnabled) {
                startAutoRefresh();
            }
        });
        
        // Cleanup on page unload
        window.addEventListener('beforeunload', stopAutoRefresh);
    </script>
</body>
</html>'''

def main():
    print("🏠 Homelab Health Dashboard")
    print(f"Starting server on port {CONFIG['port']}")
    
    # Initial health check
    print("Performing initial health check...")
    update_health_data()
    
    # Start background update thread
    print("Starting background health monitoring...")
    update_thread = threading.Thread(target=background_update, daemon=True)
    update_thread.start()
    
    # Start web server
    server = HTTPServer(('', CONFIG['port']), HealthDashboardHandler)
    
    print(f"\n✅ Dashboard available at:")
    print(f"   http://localhost:{CONFIG['port']}")
    print(f"   http://friday.lab.thewortmans.org:{CONFIG['port']}")
    print(f"\n🔄 Auto-refresh every {CONFIG['refresh_interval']} seconds")
    print("\nPress Ctrl+C to stop")
    
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n\n👋 Shutting down...")
        server.shutdown()
        server.server_close()

if __name__ == '__main__':
    main()