package com.linkedpipes.plugin.loader.scp;

import com.jcraft.jsch.Channel;
import com.jcraft.jsch.ChannelExec;
import com.jcraft.jsch.JSch;
import com.jcraft.jsch.JSchException;
import com.jcraft.jsch.KeyPair;
import com.jcraft.jsch.Session;
import com.linkedpipes.etl.executor.api.v1.LpException;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.util.Collection;
import org.apache.commons.io.IOUtils;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

/**
 * This class is not thread save.
 * It is build around https://github.com/mwiede/jsch library. *
 */
class ScpClient implements AutoCloseable {

    private static final Logger LOG = LoggerFactory.getLogger(ScpClient.class);

    private static final int DATA_AWAIT_SLEEP_MS = 1000;

    private static final int DATA_AWAIT_MAX_ITERATIONS = 10;

    private static final int COMMAND_WAIT_MS = 500;

    @FunctionalInterface
    interface ChanelConsumer {

        void accept(ChannelExec channel) throws Exception;
    }

    private final JSch jsch = new JSch();

    private final int timeOut;

    private Session session = null;

    private OutputStream remoteOutput;

    private OutputStream remoteError;

    private InputStream remoteInput;

    public ScpClient(int timeOut) {
        this.timeOut = timeOut;
    }

    public void connectWithPassword(String hostname, int port, String username, String password) throws Exception {
        this.session = jsch.getSession(username, hostname, port);
        this.session.setPassword(password);
        connect();
    }

    /**
     * @param privateKey Content of a file with the private key.
     */
    public void connectWithPrivateKey(String hostname, int port, String username, String privateKey) throws Exception {
        addPrivateKey(privateKey);
        this.session = jsch.getSession(username, hostname, port);
        this.session.setConfig("PreferredAuthentications", "publickey");
        connect();
    }

    private void addPrivateKey(String privateKey) throws LpException {
        byte[] content = privateKey.getBytes(StandardCharsets.UTF_8);
        try {
            KeyPair keyPair = KeyPair.load(jsch, content, null);
            boolean encrypted = keyPair.isEncrypted();
            keyPair.dispose();
            if (encrypted) {
                throw new LpException("Private key is protected by a passphrase, which is not supported.");
            }
            jsch.addIdentity("private-key", content, null, null);
        } catch (JSchException ex) {
            throw new LpException("Can't read the private key.", ex);
        }
    }

    private void connect() throws Exception {
        LOG.debug("connect ...");
        this.session.setTimeout(this.timeOut);
        configureSession();
        this.session.connect();
        LOG.debug("session.isConnected: {}", session.isConnected());
        LOG.debug("connect ... done");
    }

    private void configureSession() {
        java.util.Properties config = new java.util.Properties();
        config.put("StrictHostKeyChecking", "no");
        this.session.setConfig(config);
    }

    public void createDirectory(String directory) throws Exception {
        LOG.info("createDirectory ...");
        withChannelExec((channel) -> {
            String command = this.createDirectoryCommand(directory);
            channel.setCommand(command);
            this.executeChannel(channel);
        });
        LOG.info("createDirectory ... done");
    }

    private String createDirectoryCommand(String directory) {
        return "[ -d " + directory + " ] || mkdir " + directory;
    }

    private void withChannelExec(ChanelConsumer consumer) throws Exception {
        ChannelExec channel = null;
        try {
            channel = (ChannelExec) this.session.openChannel("exec");
            consumer.accept(channel);
        } finally {
            if (channel != null) {
                channel.disconnect();
            }
        }
    }

    private void executeChannel(ChannelExec channel) throws Exception {
        ByteArrayOutputStream errorStream = new ByteArrayOutputStream();
        channel.setErrStream(errorStream);
        ByteArrayOutputStream outputStream = new ByteArrayOutputStream();
        channel.setExtOutputStream(errorStream);
        //
        channel.connect();
        LOG.debug("Waiting for command to complete ...");
        this.waitTillCommandIsFinished(channel);
        LOG.debug("Reading response status ...");
        int status = channel.getExitStatus();
        LOG.info("Status code: {}", status);
        switch (status) {
            case -1: // Fail with no output - command is not done yet?
                throw new LpException("Action failed (-1).");
            case 0: // Ok
                LOG.info("Stderr: {}", errorStream.toString());
                LOG.info("Stdout: {}", outputStream.toString());
                return;
            case 1: // Failure
            case 2: // Critical failure
                LOG.info("Stderr: {}", errorStream.toString());
                LOG.info("Stdout: {}", outputStream.toString());
                throw new LpException("Action failed, see log for more information.");
            default:
                throw new LpException("Unexpected status: {}", status);
        }
    }

    private void waitTillCommandIsFinished(Channel channel) {
        while (!channel.isClosed()) {
            try {
                Thread.sleep(COMMAND_WAIT_MS);
            } catch (Exception e) {
                // No operation here.
            }
        }
    }

    public void clearDirectory(String directory) throws Exception {
        String command = "`[ -d " + directory + " ] && rm -r " + directory + "/* || :`";
        LOG.info("clearDirectory ... : {}", command);
        withChannelExec((channel) -> {
            channel.setCommand(command);
            executeChannel(channel);
        });
        LOG.info("clearDirectory ... done");
    }

    public void uploadDirectories(String directory, Collection<File> directories) throws Exception {
        LOG.info("uploadDirectories ...");
        String command = "scp -r -t -d " + directory;
        withChannelExec((channel) -> {
            ByteArrayOutputStream errorStream = new ByteArrayOutputStream();
            channel.setErrStream(errorStream);
            this.remoteError = errorStream;
            try (OutputStream remoteOutput = channel.getOutputStream();
                    InputStream remoteInput = channel.getInputStream()) {
                this.remoteOutput = remoteOutput;
                this.remoteInput = remoteInput;
                //
                channel.setCommand(command);
                channel.connect();
                this.checkResponseStream();
                for (File file : directories) {
                    this.sendDirectory(file);
                }
            }
        });
        LOG.info("uploadDirectories ... done");
    }

    private void sendDirectory(File sourceDirectory) throws IOException, LpException {
        for (File file : sourceDirectory.listFiles()) {
            if (file.isDirectory()) {
                this.sendDirectory(file, file.getName());
            }
            if (file.isFile()) {
                this.sendFile(file, file.getName());
            }
        }
    }

    private void sendDirectory(File sourceDirectory, String directoryName) throws IOException, LpException {
        LOG.debug("Sending directory: {} ... ", directoryName);
        // Send command.
        String command = "D0755 0 " + directoryName + "\n";
        this.remoteOutput.write(command.getBytes());
        this.remoteOutput.flush();
        this.checkResponseStream();
        // Scan for files.
        sendDirectory(sourceDirectory);
        this.remoteOutput.write("E\n".getBytes());
        this.remoteOutput.flush();
        this.checkResponseStream();
        LOG.debug("Sending directory: {} ... done", directoryName);
    }

    private void sendFile(File sourceFile, String fileName) throws IOException, LpException {
        LOG.debug("Sending file: {} ... ", fileName);
        if (fileName.indexOf('/') > 0) {
            throw new IllegalArgumentException("File name '" + fileName + "'");
        }
        // Send command for new file.
        final Long fileSize = sourceFile.length();
        String command = "C0644 " + fileSize + " " + fileName + "\n";
        this.remoteOutput.write(command.getBytes());
        this.remoteOutput.flush();
        this.checkResponseStream();
        // Copy file.
        try (InputStream sourceFileStream = new FileInputStream(sourceFile)) {
            IOUtils.copy(sourceFileStream, this.remoteOutput);
        }
        this.remoteOutput.flush();
        // Write '\0' as the end of file.
        this.remoteOutput.write(0);
        this.remoteOutput.flush();
        // Check status.
        this.checkResponseStream();
        LOG.debug("Sending file: {} ... done", fileName);
    }

    private void checkResponseStream() throws IOException, LpException {
        int response = this.remoteInput.read();
        LOG.debug("Response: {}", response);
        switch (response) {
            case -1: // No response from server.
                throw new LpException("No response from server!");
            case 0: // Success.
                break;
            case 1:
            case 2:
                throw new LpException("Error:    \n{}    \n{}", this.readResponse(), this.remoteError.toString());
            default:
                throw new LpException("Invalid response: {}", response);
        }
    }

    private String readResponse() throws IOException {
        LOG.debug("reading response from input stream ...");
        if (this.remoteInput == null) {
            return "Stream is set to null";
        }
        this.waitForData(this.remoteInput);
        StringBuffer buffer = new StringBuffer();
        while (this.remoteInput.available() > 0) {
            int value = this.remoteInput.read();
            if (value == 0 || value == -1) {
                break;
            }
            buffer.append((char) value);
        }
        LOG.debug("reading response from input stream ... done");
        return buffer.toString();
    }

    private void waitForData(InputStream stream) throws IOException {
        int waitCounter = 0;
        do {
            try {
                Thread.sleep(DATA_AWAIT_SLEEP_MS);
            } catch (Exception e) {
                // No operation here.
            }
            ++waitCounter;
            if (waitCounter > DATA_AWAIT_MAX_ITERATIONS) {
                throw new IOException(
                        "No data arrived in time: " + (DATA_AWAIT_MAX_ITERATIONS * DATA_AWAIT_SLEEP_MS) + " ms");
            }
        } while (stream.available() == 0);
    }

    @Override
    public void close() {
        if (this.session != null) {
            this.session.disconnect();
        }
    }
}
