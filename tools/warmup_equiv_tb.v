// Three-way equivalence testbench for the warmup design:
//   dut_ref : reference synthesized netlist (warmup/01_netlist.v)
//   dut_rec : netlist recovered from the GDS by gds_extract + emit_netlist
//   golden  : behavioral re-implementation of warmup/00_source.v
// Drives a directed A+B==496 test, then random stimulus with reset pulses,
// checking all three S outputs agree every cycle.

`timescale 1ns/1ps

module warmup_equiv_tb;
  reg clk = 0, rst_n = 0, en = 0, A = 0, B = 0;
  wire s_ref, s_rec;

  adder_demo dut_ref (.clk(clk), .rst_n(rst_n), .en(en), .A(A), .B(B), .S(s_ref));
  recovered  dut_rec (.clk(clk), .rst_n(rst_n), .en(en), .A(A), .B(B), .S(s_rec));

  // Behavioral golden model (mirrors 00_source.v).
  reg [7:0] ga = 0, gb = 0;
  always @(posedge clk or negedge rst_n)
    if (!rst_n) begin ga <= 0; gb <= 0; end
    else if (en) begin ga <= {ga[6:0], A}; gb <= {gb[6:0], B}; end
  wire s_gold = (ga + gb == 9'd496);

  always #5 clk = ~clk;

  integer errors = 0;
  task check;
    if (s_ref !== s_rec || s_ref !== s_gold) begin
      errors = errors + 1;
      $display("MISMATCH t=%0t ref=%b rec=%b gold=%b (ga=%0d gb=%0d)",
               $time, s_ref, s_rec, s_gold, ga, gb);
    end
  endtask

  integer i;
  reg [7:0] va, vb;
  initial begin
    // reset
    @(negedge clk); rst_n = 1;

    // Directed test: shift in 248 + 248 = 496, expect success.
    va = 8'd248; vb = 8'd248; en = 1;
    for (i = 7; i >= 0; i = i - 1) begin
      A = va[i]; B = vb[i];
      @(negedge clk); check;
    end
    en = 0; @(negedge clk); check;
    if (s_ref !== 1'b1 || s_rec !== 1'b1)
      begin errors = errors + 1; $display("FAIL: 248+248 did not raise S"); end
    else
      $display("directed test: S=1 for A+B=496 on both netlists");

    // Random stimulus with occasional reset pulses.
    for (i = 0; i < 20000; i = i + 1) begin
      A = $random; B = $random; en = $random;
      if (($random & 8'hff) == 0) begin
        rst_n = 0; @(negedge clk); rst_n = 1;
      end
      @(negedge clk); check;
    end

    if (errors == 0) $display("PASS: all three implementations agree");
    else $display("FAIL: %0d mismatches", errors);
    $finish;
  end
endmodule
