"""
Windows上使用cpolar将MCP服务发布到公网的Demo
使用二级子域名：zjl-mcp
"""

import subprocess
import time
import sys
import os
import signal
from pathlib import Path

class CpolarMCPDemo:
    def __init__(self):
        self.mcp_port = 8002
        self.subdomain = "zjl-mcp"
        self.mcp_process = None
        self.cpolar_process = None
        
    def check_cpolar_installed(self):
        """检查cpolar是否已安装"""
        try:
            result = subprocess.run(
                ['cpolar', 'version'],
                capture_output=True,
                text=True,
                timeout=5
            )
            if result.returncode == 0:
                print(f"✓ cpolar已安装: {result.stdout.strip()}")
                return True
        except FileNotFoundError:
            print("✗ cpolar未安装或未添加到PATH")
            print("\n请按以下步骤安装cpolar：")
            print("1. 访问 https://www.cpolar.com/")
            print("2. 下载Windows版本并安装")
            print("3. 注册账号并登录")
            print("4. 配置二级子域名 'zjl-mcp'")
            return False
        except Exception as e:
            print(f"✗ 检查cpolar时出错: {e}")
            return False
    
    def check_cpolar_auth(self):
        """检查cpolar是否已认证"""
        try:
            # 检查cpolar配置文件
            config_path = Path.home() / ".cpolar" / "cpolar.yml"
            if config_path.exists():
                print(f"✓ cpolar配置文件存在: {config_path}")
                return True
            else:
                print("✗ cpolar未认证")
                print("\n请运行以下命令进行认证：")
                print("  cpolar authtoken <your-token>")
                print("\n获取token: https://dashboard.cpolar.com/auth")
                return False
        except Exception as e:
            print(f"检查cpolar认证时出错: {e}")
            return False
    
    def start_mcp_server(self):
        """启动MCP服务器"""
        print(f"\n{'='*60}")
        print("启动MCP服务器...")
        print(f"{'='*60}")
        
        try:
            # 设置环境变量
            env = os.environ.copy()
            env["MCP_SERVER_PORT"] = str(self.mcp_port)
            env["MCP_SERVER_HOST"] = "0.0.0.0"  # 允许外部访问
            
            # 启动MCP服务器
            self.mcp_process = subprocess.Popen(
                [sys.executable, "mcp_server.py"],
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                bufsize=1,
                universal_newlines=True
            )
            
            print(f"✓ MCP服务器启动中... (PID: {self.mcp_process.pid})")
            print(f"  监听端口: {self.mcp_port}")
            
            # 等待服务器启动
            time.sleep(3)
            
            if self.mcp_process.poll() is None:
                print("✓ MCP服务器运行正常")
                return True
            else:
                stdout, stderr = self.mcp_process.communicate()
                print(f"✗ MCP服务器启动失败")
                if stdout:
                    print(f"输出: {stdout}")
                if stderr:
                    print(f"错误: {stderr}")
                return False
                
        except Exception as e:
            print(f"✗ 启动MCP服务器时出错: {e}")
            return False
    
    def start_cpolar_tunnel(self):
        """启动cpolar隧道"""
        print(f"\n{'='*60}")
        print("启动cpolar隧道...")
        print(f"{'='*60}")
        
        try:
            # cpolar http命令：将本地端口映射到指定的二级子域名
            # 格式: cpolar http -subdomain=<subdomain> <port>
            cmd = [
                'cpolar',
                'http',
                f'-subdomain={self.subdomain}',
                str(self.mcp_port)
            ]
            
            print(f"执行命令: {' '.join(cmd)}")
            
            self.cpolar_process = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                bufsize=1,
                universal_newlines=True
            )
            
            print(f"✓ cpolar隧道启动中... (PID: {self.cpolar_process.pid})")
            
            # 等待隧道建立
            time.sleep(3)
            
            if self.cpolar_process.poll() is None:
                print("✓ cpolar隧道运行正常")
                print(f"\n{'='*60}")
                print("公网访问地址:")
                print(f"{'='*60}")
                print(f"  HTTP:  http://{self.subdomain}.vip.cpolar.cn")
                print(f"  HTTPS: https://{self.subdomain}.vip.cpolar.cn")
                print(f"  MCP SSE端点: http://{self.subdomain}.vip.cpolar.cn/sse")
                print(f"{'='*60}")
                return True
            else:
                stdout, stderr = self.cpolar_process.communicate()
                print(f"✗ cpolar隧道启动失败")
                if stdout:
                    print(f"输出: {stdout}")
                if stderr:
                    print(f"错误: {stderr}")
                print("\n可能的原因：")
                print("1. 未登录cpolar账号")
                print("2. 二级子域名配置错误或未配置")
                print("3. 二级子域名已被占用")
                print("\n请访问 https://dashboard.cpolar.com/ 检查配置")
                return False
                
        except Exception as e:
            print(f"✗ 启动cpolar隧道时出错: {e}")
            return False
    
    def monitor_services(self):
        """监控服务状态"""
        print(f"\n{'='*60}")
        print("服务监控中... (按 Ctrl+C 停止)")
        print(f"{'='*60}\n")
        
        try:
            while True:
                # 检查MCP服务器状态
                if self.mcp_process and self.mcp_process.poll() is not None:
                    print("\n✗ MCP服务器已停止")
                    break
                
                # 检查cpolar隧道状态
                if self.cpolar_process and self.cpolar_process.poll() is not None:
                    print("\n✗ cpolar隧道已停止")
                    break
                
                # 读取MCP服务器输出
                if self.mcp_process and self.mcp_process.stdout:
                    line = self.mcp_process.stdout.readline()
                    if line:
                        print(f"[MCP] {line.strip()}")
                
                time.sleep(1)
                
        except KeyboardInterrupt:
            print("\n\n收到停止信号，正在关闭服务...")
    
    def stop_services(self):
        """停止所有服务"""
        print(f"\n{'='*60}")
        print("停止服务...")
        print(f"{'='*60}")
        
        # 停止MCP服务器
        if self.mcp_process:
            try:
                print("停止MCP服务器...")
                self.mcp_process.terminate()
                self.mcp_process.wait(timeout=5)
                print("✓ MCP服务器已停止")
            except subprocess.TimeoutExpired:
                print("强制终止MCP服务器...")
                self.mcp_process.kill()
                print("✓ MCP服务器已强制终止")
            except Exception as e:
                print(f"停止MCP服务器时出错: {e}")
        
        # 停止cpolar隧道
        if self.cpolar_process:
            try:
                print("停止cpolar隧道...")
                self.cpolar_process.terminate()
                self.cpolar_process.wait(timeout=5)
                print("✓ cpolar隧道已停止")
            except subprocess.TimeoutExpired:
                print("强制终止cpolar隧道...")
                self.cpolar_process.kill()
                print("✓ cpolar隧道已强制终止")
            except Exception as e:
                print(f"停止cpolar隧道时出错: {e}")
        
        print(f"\n{'='*60}")
        print("所有服务已停止")
        print(f"{'='*60}")
    
    def run(self):
        """运行Demo"""
        print(f"\n{'='*60}")
        print("cpolar MCP服务发布Demo")
        print(f"{'='*60}")
        print(f"本地端口: {self.mcp_port}")
        print(f"二级子域名: {self.subdomain}")
        print(f"{'='*60}\n")
        
        try:
            # 1. 检查cpolar是否安装
            if not self.check_cpolar_installed():
                return
            
            # 2. 检查cpolar是否已认证
            if not self.check_cpolar_auth():
                return
            
            # 3. 启动MCP服务器
            if not self.start_mcp_server():
                return
            
            # 4. 启动cpolar隧道
            if not self.start_cpolar_tunnel():
                self.stop_services()
                return
            
            # 5. 监控服务
            self.monitor_services()
            
        except Exception as e:
            print(f"\n运行时出错: {e}")
            import traceback
            traceback.print_exc()
        
        finally:
            # 6. 停止服务
            self.stop_services()


def main():
    """主函数"""
    demo = CpolarMCPDemo()
    demo.run()


if __name__ == "__main__":
    main()

