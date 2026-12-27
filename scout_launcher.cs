using System;
using System.IO;
using System.Net;
using System.Diagnostics;
using System.Threading;
using System.Text;

class ScoutLauncher
{
    private static HttpListener listener;
    private static string rootDir;
    private static string baseDir;
    private static int port = 8000;
    private static Process backendProcess;

    static void Main(string[] args)
    {
        Console.Title = "ScoutAI Launcher";
        Console.ForegroundColor = ConsoleColor.Cyan;
        Console.WriteLine("==================================================");
        Console.WriteLine("             ScoutAI Launcher & Server            ");
        Console.WriteLine("==================================================");
        Console.ResetColor();

        // Locate project root containing backend/agent_6
        string exeDir = AppDomain.CurrentDomain.BaseDirectory;
        string dir = exeDir;
        bool found = false;
        for (int i = 0; i < 6; i++)
        {
            string check = Path.Combine(dir, "backend", "agent_6");
            if (Directory.Exists(check))
            {
                rootDir = Path.GetFullPath(dir);
                baseDir = Path.GetFullPath(check);
                found = true;
                break;
            }
            string parent = Path.GetDirectoryName(dir);
            if (string.IsNullOrEmpty(parent) || parent == dir) break;
            dir = parent;
        }

        if (!found)
        {
            Console.ForegroundColor = ConsoleColor.Red;
            Console.WriteLine("Error: Could not locate 'backend\\agent_6' directory.");
            Console.WriteLine("Please make sure this executable is run from the ScoutAI project root.");
            Console.ResetColor();
            Console.WriteLine("\nPress any key to exit...");
            Console.ReadKey();
            return;
        }

        Console.WriteLine("Project root : {0}", rootDir);
        Console.WriteLine("Frontend dir : {0}", baseDir);

        bool backendReady = StartFlaskBackend();
        string url;

        if (backendReady)
        {
            url = "http://localhost:5000/";
            Console.ForegroundColor = ConsoleColor.Green;
            Console.WriteLine("Flask backend & UI online at: {0}", url);
            Console.ResetColor();
        }
        else
        {
            Console.ForegroundColor = ConsoleColor.Yellow;
            Console.WriteLine("Starting fallback static UI server (API features unavailable)...");
            Console.ResetColor();
            if (!StartStaticServer())
            {
                Console.ForegroundColor = ConsoleColor.Red;
                Console.WriteLine("Error: Failed to bind to a local port for the HTTP server.");
                Console.ResetColor();
                Console.WriteLine("\nPress any key to exit...");
                Console.ReadKey();
                return;
            }
            url = string.Format("http://localhost:{0}/Demo.html", port);
            Console.ForegroundColor = ConsoleColor.Green;
            Console.WriteLine("Static server started at: {0}", url);
            Console.ResetColor();
        }

        Console.WriteLine("\nOpening ScoutAI in your default browser...");
        try
        {
            Process.Start(new ProcessStartInfo
            {
                FileName = url,
                UseShellExecute = true
            });
        }
        catch (Exception ex)
        {
            Console.ForegroundColor = ConsoleColor.Yellow;
            Console.WriteLine("Could not open browser automatically: {0}", ex.Message);
            Console.WriteLine("Please open your browser manually and go to: {0}", url);
            Console.ResetColor();
        }

        Console.WriteLine();
        Console.ForegroundColor = ConsoleColor.Yellow;
        Console.WriteLine("Keep this window open to keep ScoutAI running.");
        Console.WriteLine("Press Ctrl+C or close this window to stop the server.");
        Console.ResetColor();
        Console.WriteLine("--------------------------------------------------");

        AutoResetEvent keepAlive = new AutoResetEvent(false);
        Console.CancelKeyPress += (sender, e) =>
        {
            e.Cancel = true;
            keepAlive.Set();
        };
        AppDomain.CurrentDomain.ProcessExit += (sender, e) => Cleanup();

        keepAlive.WaitOne();
        Cleanup();
    }

    private static string FindPythonExecutable()
    {
        string[] candidates = new string[]
        {
            Path.Combine(rootDir, "backend", "source", "Scripts", "python.exe"),
            Path.Combine(rootDir, ".venv", "Scripts", "python.exe"),
            Path.Combine(rootDir, "backend", "venv", "Scripts", "python.exe")
        };

        foreach (string path in candidates)
        {
            if (File.Exists(path)) return path;
        }
        return "python";
    }

    private static bool StartFlaskBackend()
    {
        // Check if backend is already running on port 5000
        if (CheckBackendHealth())
        {
            Console.WriteLine("Detected existing ScoutAI backend on port 5000.");
            return true;
        }

        string appScript = Path.Combine(rootDir, "backend", "app.py");
        if (!File.Exists(appScript))
        {
            Console.WriteLine("backend\\app.py not found.");
            return false;
        }

        string pythonExe = FindPythonExecutable();
        Console.WriteLine("Starting backend using: {0}", pythonExe);

        try
        {
            backendProcess = new Process();
            backendProcess.StartInfo = new ProcessStartInfo
            {
                FileName = pythonExe,
                Arguments = string.Format("\"{0}\"", appScript),
                WorkingDirectory = rootDir,
                UseShellExecute = false,
                CreateNoWindow = false
            };
            backendProcess.Start();

            for (int i = 0; i < 25; i++)
            {
                if (backendProcess.HasExited) break;
                if (CheckBackendHealth()) return true;
                Thread.Sleep(400);
            }
        }
        catch (Exception ex)
        {
            Console.ForegroundColor = ConsoleColor.Red;
            Console.WriteLine("Failed to start Flask backend: {0}", ex.Message);
            Console.ResetColor();
        }
        return false;
    }

    private static bool CheckBackendHealth()
    {
        try
        {
            HttpWebRequest req = (HttpWebRequest)WebRequest.Create("http://localhost:5000/health");
            req.Timeout = 800;
            using (HttpWebResponse resp = (HttpWebResponse)req.GetResponse())
            {
                return resp.StatusCode == HttpStatusCode.OK;
            }
        }
        catch
        {
            return false;
        }
    }

    private static bool StartStaticServer()
    {
        while (port < 9000)
        {
            try
            {
                listener = new HttpListener();
                listener.Prefixes.Add(string.Format("http://localhost:{0}/", port));
                listener.Start();
                Thread serverThread = new Thread(Listen);
                serverThread.IsBackground = true;
                serverThread.Start();
                return true;
            }
            catch (HttpListenerException)
            {
                port++;
            }
        }
        return false;
    }

    private static void Cleanup()
    {
        try
        {
            if (listener != null && listener.IsListening)
            {
                listener.Stop();
            }
        }
        catch { }

        try
        {
            if (backendProcess != null && !backendProcess.HasExited)
            {
                backendProcess.Kill();
                backendProcess.WaitForExit(2000);
            }
        }
        catch { }
    }

    private static void Listen()
    {
        while (listener.IsListening)
        {
            try
            {
                HttpListenerContext context = listener.GetContext();
                ThreadPool.QueueUserWorkItem(ProcessRequest, context);
            }
            catch { }
        }
    }

    private static void ProcessRequest(object state)
    {
        HttpListenerContext context = (HttpListenerContext)state;
        HttpListenerRequest request = context.Request;
        HttpListenerResponse response = context.Response;

        try
        {
            string rawPath = request.Url.LocalPath.TrimStart('/');
            if (string.IsNullOrEmpty(rawPath)) rawPath = "Demo.html";

            string filePath = Path.GetFullPath(Path.Combine(baseDir, rawPath));
            if (!filePath.StartsWith(baseDir, StringComparison.OrdinalIgnoreCase))
            {
                response.StatusCode = (int)HttpStatusCode.Forbidden;
                response.Close();
                return;
            }

            if (File.Exists(filePath))
            {
                byte[] content = File.ReadAllBytes(filePath);
                response.ContentType = GetContentType(filePath);
                response.ContentLength64 = content.Length;
                response.OutputStream.Write(content, 0, content.Length);
                response.StatusCode = (int)HttpStatusCode.OK;
            }
            else
            {
                response.StatusCode = (int)HttpStatusCode.NotFound;
                byte[] errorBytes = Encoding.UTF8.GetBytes("File Not Found");
                response.OutputStream.Write(errorBytes, 0, errorBytes.Length);
            }
        }
        catch (Exception ex)
        {
            response.StatusCode = (int)HttpStatusCode.InternalServerError;
            try
            {
                byte[] errorBytes = Encoding.UTF8.GetBytes(ex.Message);
                response.OutputStream.Write(errorBytes, 0, errorBytes.Length);
            }
            catch { }
        }
        finally
        {
            try { response.Close(); } catch { }
        }
    }

    private static string GetContentType(string filePath)
    {
        string ext = Path.GetExtension(filePath).ToLower();
        switch (ext)
        {
            case ".html": return "text/html; charset=utf-8";
            case ".css": return "text/css; charset=utf-8";
            case ".js": return "application/javascript; charset=utf-8";
            case ".jsx": return "text/javascript; charset=utf-8";
            case ".json": return "application/json; charset=utf-8";
            case ".png": return "image/png";
            case ".jpg":
            case ".jpeg": return "image/jpeg";
            case ".gif": return "image/gif";
            case ".svg": return "image/svg+xml";
            case ".ico": return "image/x-icon";
            default: return "application/octet-stream";
        }
    }
}
